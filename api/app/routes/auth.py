from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..deps import current_user, err
from ..models import User
from ..services import security
from ..services.jobqueue import rate_limit

router = APIRouter(prefix="/api/auth", tags=["auth"])


class SignupIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)
    name: str = Field(default="", max_length=120)


class LoginIn(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=200)


def user_out(u: User) -> dict:
    return {"id": str(u.id), "email": u.email, "name": u.name}


def _set_cookie(resp: Response, u: User) -> None:
    resp.set_cookie(
        security.ADMIN_COOKIE, security.admin_session(u.id), max_age=security.ADMIN_MAX_AGE,
        httponly=True, samesite="lax", secure=get_settings().cookie_secure, path="/",
    )


@router.post("/signup")
def signup(body: SignupIn, request: Request, response: Response, db: Session = Depends(get_db)):
    if not get_settings().allow_signup:
        raise err(403, "signup_closed", "New accounts are turned off on this server.")
    rate_limit("signup", security.client_ip(request), (10, 3600))
    if db.scalar(select(User).where(User.email == body.email)):
        raise err(409, "email_taken", "An account with this email already exists.")
    u = User(email=body.email, password_hash=security.hash_secret(body.password), name=body.name.strip())
    db.add(u)
    db.commit()
    _set_cookie(response, u)
    return user_out(u)


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    rate_limit("login", security.client_ip(request), (10, 900))
    u = db.scalar(select(User).where(User.email == body.email))
    if u is None or not security.verify_secret(u.password_hash, body.password):
        raise err(401, "bad_login", "Email or password is wrong.")
    _set_cookie(response, u)
    return user_out(u)


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(security.ADMIN_COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return user_out(user)
