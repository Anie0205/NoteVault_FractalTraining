# Soft Delete for Notes

## Design Decisions
- **Nullable, indexed `deleted_at` column:** Added `deleted_at: Mapped[datetime | None]` to `Note` with `nullable=True`, `index=True`, and no default so existing notes remain active. `NULL` means active; a UTC timestamp means trashed.
- **Centralized active-note filtering:** All active note reads (`GET /notes`, `GET /notes/{id}`, `PATCH /notes/{id}`, and soft `DELETE /notes/{id}`) go through `_active_notes_query(user)` in `app/services/note_service.py` to avoid duplicated filters and accidental leaks.
- **Separate lookup for trash actions:** `restore_note` and `permanent_delete_note` use `_get_owned_note_any_state(db, user, note_id)` so they can distinguish between a missing/unowned note (`404`) and an active note (`409`).
- **Route ordering:** `GET /notes/trash` and `DELETE /notes/trash` are declared before `/{note_id}` in `app/routers/notes.py` so FastAPI does not try to parse `"trash"` as an integer `note_id`.
- **Bonus purge:** `note_service.purge_expired_trash(db, older_than_days=30)` permanently deletes notes trashed more than 30 days ago.

## Leak Points Found & Handled
1. **Direct `db.get(Note, note_id)` in `get_owned_note`:** Previously fetched notes by primary key without checking `deleted_at`. Replaced with `_active_notes_query(user).where(Note.id == note_id)`, which automatically protects `GET /notes/{id}`, `PATCH /notes/{id}`, and repeated `DELETE /notes/{id}` calls.
2. **ORM Relationships (`User.notes` and `Tag.notes`):** SQLAlchemy relationships load all linked `Note` rows without applying `deleted_at IS NULL`. Neither relationship is currently exposed directly by an endpoint, and all note queries are routed through `note_service._active_notes_query` rather than reading `user.notes` or `tag.notes`. Leaving `User.notes` unfiltered also ensures `cascade="all, delete-orphan"` still cleans up trashed notes if a user is deleted.

## Usage & Testing
- Apply migration: `uv run alembic upgrade head` (rollback: `uv run alembic downgrade -1`)
- Run tests against a separate `notes_test` database:
  ```bash
  TEST_DATABASE_URL="mysql+pymysql://<user>:<pass>@localhost:3306/notes_test" uv run pytest
