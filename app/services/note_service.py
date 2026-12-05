from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import Select, delete, select
from sqlalchemy.orm import Session

from app.models import Note, User
from app.schemas import NoteCreate, NoteUpdate


def _utc_now() -> datetime:
    """Naive UTC timestamp compatible with MySQL DATETIME."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _active_notes_query(user: User) -> Select[tuple[Note]]:
    """Single source of truth for querying a user's active (non-deleted) notes."""
    return select(Note).where(Note.user_id == user.id, Note.deleted_at.is_(None))


def _get_owned_note_any_state(db: Session, user: User, note_id: int) -> Note:
    """Fetch a note owned by the user regardless of whether it is active or trashed."""
    note = db.scalar(select(Note).where(Note.id == note_id, Note.user_id == user.id))
    if note is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Note not found"
        )
    return note


def get_owned_note(db: Session, user: User, note_id: int) -> Note:
    note = db.scalar(_active_notes_query(user).where(Note.id == note_id))
    if note is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Note not found"
        )
    return note


def list_notes(db: Session, user: User) -> list[Note]:
    stmt = _active_notes_query(user).order_by(
        Note.is_pinned.desc(), Note.updated_at.desc()
    )
    return list(db.scalars(stmt))


def create_note(db: Session, user: User, payload: NoteCreate) -> Note:
    note = Note(**payload.model_dump(), user_id=user.id)
    db.add(note)
    db.commit()
    db.refresh(note)
    return note


def update_note(db: Session, user: User, note_id: int, payload: NoteUpdate) -> Note:
    note = get_owned_note(db, user, note_id)
    changes = payload.model_dump(exclude_unset=True, exclude_none=True)
    for field, value in changes.items():
        setattr(note, field, value)

    db.commit()
    db.refresh(note)
    return note


def delete_note(db: Session, user: User, note_id: int) -> None:
    note = get_owned_note(db, user, note_id)
    note.deleted_at = _utc_now()
    db.commit()


def list_trashed_notes(db: Session, user: User) -> list[Note]:
    stmt = (
        select(Note)
        .where(Note.user_id == user.id, Note.deleted_at.is_not(None))
        .order_by(Note.deleted_at.desc())
    )
    return list(db.scalars(stmt))


def empty_trash(db: Session, user: User) -> None:
    stmt = delete(Note).where(Note.user_id == user.id, Note.deleted_at.is_not(None))
    db.execute(stmt)
    db.commit()


def restore_note(db: Session, user: User, note_id: int) -> Note:
    note = _get_owned_note_any_state(db, user, note_id)
    if note.deleted_at is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Note is not in the trash"
        )
    note.deleted_at = None
    db.commit()
    db.refresh(note)
    return note


def permanent_delete_note(db: Session, user: User, note_id: int) -> None:
    note = _get_owned_note_any_state(db, user, note_id)
    if note.deleted_at is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Note must be in the trash before permanent deletion",
        )
    db.delete(note)
    db.commit()


def purge_expired_trash(db: Session, older_than_days: int = 30) -> int:
    """Bonus: permanently delete notes trashed more than `older_than_days` ago."""
    cutoff = _utc_now() - timedelta(days=older_than_days)
    stmt = delete(Note).where(Note.deleted_at.is_not(None), Note.deleted_at < cutoff)
    result = db.execute(stmt)
    db.commit()
    return result.rowcount or 0