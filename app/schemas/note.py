from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class NoteBase(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = ""
    is_pinned: bool = False


# Client JSON ---> FastAPI ---> Pydantic model (can convert via .model_dump() to dict)
class NoteCreate(NoteBase):
    pass


# Client JSON ---> FastAPI ---> Pydantic model (can convert via .model_dump(exclude_unset=True))
class NoteUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    content: str | None = None
    is_pinned: bool | None = None


# DB ---> SQLAlchemy object ---> Pydantic model via NoteRead.model_validate(obj)
class NoteRead(NoteBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    created_at: datetime
    updated_at: datetime

class NoteTrashRead(NoteRead):
    deleted_at: datetime