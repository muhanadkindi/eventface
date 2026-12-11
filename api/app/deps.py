import uuid

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .db import get_db
from .models import Event, User
from .services import security


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(security.ADMIN_COOKIE)
    uid = security.unsign("admin", token, security.ADMIN_MAX_AGE) if token else None
    user = db.get(User, uuid.UUID(uid)) if uid else None
    if user is None:
        raise HTTPException(401, detail={"code": "not_signed_in", "message": "Please log in."})
    return user


def owned_event(event_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> Event:
    ev = db.get(Event, event_id)
    if ev is None or ev.owner_id != user.id:
        raise HTTPException(404, detail={"code": "not_found", "message": "Event not found."})
    return ev


def err(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})
