from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Note, User
from app.services import note_service


def _create_note(
    client: TestClient, headers: dict[str, str], title: str = "Test Note"
) -> dict:
    resp = client.post(
        "/notes",
        json={"title": title, "content": "Body", "is_pinned": False},
        headers=headers,
    )
    assert resp.status_code == 201
    return resp.json()


def test_soft_delete_hides_note_from_list_and_get(
    client: TestClient, user_a: tuple[User, dict[str, str]]
) -> None:
    _, headers = user_a
    note = _create_note(client, headers)

    resp = client.delete(f"/notes/{note['id']}", headers=headers)
    assert resp.status_code == 204

    list_resp = client.get("/notes", headers=headers)
    assert list_resp.status_code == 200
    assert all(n["id"] != note["id"] for n in list_resp.json())

    assert client.get(f"/notes/{note['id']}", headers=headers).status_code == 404
    assert (
        client.patch(
            f"/notes/{note['id']}", json={"title": "Updated"}, headers=headers
        ).status_code
        == 404
    )


def test_soft_deleted_note_appears_in_trash_newest_first(
    client: TestClient, db: Session, user_a: tuple[User, dict[str, str]]
) -> None:
    _, headers = user_a
    note1 = _create_note(client, headers, "First")
    note2 = _create_note(client, headers, "Second")

    assert client.delete(f"/notes/{note1['id']}", headers=headers).status_code == 204
    assert client.delete(f"/notes/{note2['id']}", headers=headers).status_code == 204

    # Make note1's deleted_at clearly older than note2's for deterministic ordering
    n1 = db.get(Note, note1["id"])
    assert n1 is not None
    n1.deleted_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(
        minutes=5
    )
    db.commit()

    trash_resp = client.get("/notes/trash", headers=headers)
    assert trash_resp.status_code == 200
    items = trash_resp.json()
    assert [item["id"] for item in items] == [note2["id"], note1["id"]]
    assert all(item["deleted_at"] is not None for item in items)


def test_restore_returns_note_to_active_list(
    client: TestClient, user_a: tuple[User, dict[str, str]]
) -> None:
    _, headers = user_a
    note = _create_note(client, headers)

    assert client.delete(f"/notes/{note['id']}", headers=headers).status_code == 204
    restore_resp = client.post(f"/notes/{note['id']}/restore", headers=headers)
    assert restore_resp.status_code == 200
    assert restore_resp.json()["id"] == note["id"]

    active_ids = [n["id"] for n in client.get("/notes", headers=headers).json()]
    assert note["id"] in active_ids
    assert client.get("/notes/trash", headers=headers).json() == []


def test_restore_active_note_returns_409(
    client: TestClient, user_a: tuple[User, dict[str, str]]
) -> None:
    _, headers = user_a
    note = _create_note(client, headers)

    resp = client.post(f"/notes/{note['id']}/restore", headers=headers)
    assert resp.status_code == 409


def test_permanent_delete_active_note_returns_409(
    client: TestClient, user_a: tuple[User, dict[str, str]]
) -> None:
    _, headers = user_a
    note = _create_note(client, headers)

    resp = client.delete(f"/notes/{note['id']}/permanent", headers=headers)
    assert resp.status_code == 409


def test_permanent_delete_trashed_note_removes_from_db(
    client: TestClient, db: Session, user_a: tuple[User, dict[str, str]]
) -> None:
    _, headers = user_a
    note = _create_note(client, headers)

    assert client.delete(f"/notes/{note['id']}", headers=headers).status_code == 204
    assert (
        client.delete(f"/notes/{note['id']}/permanent", headers=headers).status_code
        == 204
    )

    assert client.get("/notes/trash", headers=headers).json() == []
    db.expire_all()
    assert db.get(Note, note["id"]) is None


def test_user_b_cannot_access_restore_or_delete_user_a_trashed_note(
    client: TestClient,
    user_a: tuple[User, dict[str, str]],
    user_b: tuple[User, dict[str, str]],
) -> None:
    _, headers_a = user_a
    _, headers_b = user_b

    note = _create_note(client, headers_a, "Alice Secret")
    assert client.delete(f"/notes/{note['id']}", headers=headers_a).status_code == 204

    assert client.get("/notes/trash", headers=headers_b).json() == []
    assert (
        client.post(f"/notes/{note['id']}/restore", headers=headers_b).status_code
        == 404
    )
    assert (
        client.delete(f"/notes/{note['id']}/permanent", headers=headers_b).status_code
        == 404
    )


def test_deleting_already_deleted_note_returns_404(
    client: TestClient, user_a: tuple[User, dict[str, str]]
) -> None:
    _, headers = user_a
    note = _create_note(client, headers)

    assert client.delete(f"/notes/{note['id']}", headers=headers).status_code == 204
    assert client.delete(f"/notes/{note['id']}", headers=headers).status_code == 404


def test_empty_trash_only_removes_current_users_trashed_notes(
    client: TestClient,
    user_a: tuple[User, dict[str, str]],
    user_b: tuple[User, dict[str, str]],
) -> None:
    _, headers_a = user_a
    _, headers_b = user_b

    active_a = _create_note(client, headers_a, "Active A")
    trashed_a = _create_note(client, headers_a, "Trashed A")
    trashed_b = _create_note(client, headers_b, "Trashed B")

    assert client.delete(f"/notes/{trashed_a['id']}", headers=headers_a).status_code == 204
    assert client.delete(f"/notes/{trashed_b['id']}", headers=headers_b).status_code == 204

    assert client.delete("/notes/trash", headers=headers_a).status_code == 204

    assert client.get("/notes/trash", headers=headers_a).json() == []
    assert [n["id"] for n in client.get("/notes", headers=headers_a).json()] == [
        active_a["id"]
    ]
    assert [n["id"] for n in client.get("/notes/trash", headers=headers_b).json()] == [
        trashed_b["id"]
    ]


def test_purge_expired_trash_deletes_notes_older_than_30_days(
    client: TestClient, db: Session, user_a: tuple[User, dict[str, str]]
) -> None:
    _, headers = user_a
    old_trashed = _create_note(client, headers, "Old Trash")
    recent_trashed = _create_note(client, headers, "Recent Trash")
    active = _create_note(client, headers, "Active")

    assert client.delete(f"/notes/{old_trashed['id']}", headers=headers).status_code == 204
    assert (
        client.delete(f"/notes/{recent_trashed['id']}", headers=headers).status_code
        == 204
    )

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    old_row = db.get(Note, old_trashed["id"])
    recent_row = db.get(Note, recent_trashed["id"])
    assert old_row is not None and recent_row is not None
    old_row.deleted_at = now - timedelta(days=31)
    recent_row.deleted_at = now - timedelta(days=10)
    db.commit()

    purged_count = note_service.purge_expired_trash(db, older_than_days=30)
    assert purged_count == 1

    db.expire_all()
    assert db.get(Note, old_trashed["id"]) is None
    assert db.get(Note, recent_trashed["id"]) is not None