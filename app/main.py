from fastapi import FastAPI, HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.database import SessionDep
from app.routers import auth, notes, users

app = FastAPI(title=settings.app_name, debug=settings.debug)
app.include_router(notes.router)
app.include_router(auth.router)
app.include_router(users.router)


@app.get("/")
def root():
    return {"message": f"Welcome to {settings.app_name}!!"}


@app.get("/health")
def health():
    return {"status": "OK"}


@app.get("/health/db")
def health_db(db: SessionDep):
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable",
        )
    return {"database": "OK"}