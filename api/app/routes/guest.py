"""Guest endpoints, reached through the QR token. No accounts; selfies never stored."""
import base64
import binascii
import os
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from zipstream import ZipStream

from ..config import get_settings
from ..db import get_db
from ..deps import err
from ..models import Event, Photo, RemovalRequest
from ..services import matching, security, storage
from ..services.jobqueue import rate_limit

router = APIRouter(prefix="/api/g", tags=["guest"])

MAX_FRAME_BYTES = 6 * 1024 * 1024


def live_event(token: str, db: Session) -> Event:
    ev = db.scalar(select(Event).where(Event.guest_token == token))
    if ev is None or ev.expires_at <= datetime.now(timezone.utc):
        raise err(404, "not_found", "This event link isn't valid or has expired.")
    return ev


def require_session(ev: Event, session: str | None) -> None:
    if not security.check_guest_session(session, ev.id):
        raise err(401, "no_session", "Please start again from the event link.")


@router.get("/{token}")
def event_info(token: str, db: Session = Depends(get_db)):
    ev = live_event(token, db)
    return {
        "name": ev.name,
        "event_date": ev.event_date.isoformat() if ev.event_date else None,
        "cover_url": storage.presign_get(ev.cover_key) if ev.cover_key else None,
        "needs_pin": ev.pin_hash is not None,
        "liveness_required": ev.liveness_required,
        "has_contact": bool(ev.contact_email),
    }


class SessionIn(BaseModel):
    consent: bool
    pin: str | None = Field(default=None, max_length=8)


@router.post("/{token}/session")
def start_session(token: str, body: SessionIn, request: Request, db: Session = Depends(get_db)):
    ev = live_event(token, db)
    if not body.consent:
        raise err(422, "consent_required", "Please agree before taking a selfie.")
    if ev.pin_hash:
        rate_limit("pin", f"{ev.id}:{security.client_ip(request)}", get_settings().rl_pin_ip)
        if not body.pin or not security.verify_secret(ev.pin_hash, body.pin):
            raise err(403, "bad_pin", "That PIN isn't right.")
    return {"session": security.guest_session(ev.id), "expires_in": get_settings().guest_session_seconds}


class SearchIn(BaseModel):
    # JPEG camera frames as base64 (data: URLs accepted). Kept in a JSON body on purpose: multipart
    # uploads over 1 MB are spooled to a temp file on disk, and selfies must never touch disk.
    frames: list[str] = Field(min_length=1, max_length=5)


def _decode_frame(raw: str) -> bytes:
    if raw.startswith("data:"):
        raw = raw.split(",", 1)[-1]
    if len(raw) > MAX_FRAME_BYTES * 4 // 3 + 4:
        raise err(413, "too_large", "Camera frame too large.")
    try:
        return base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise err(422, "bad_image", matching.MESSAGES["bad_image"])


@router.post("/{token}/search")
def search(
    token: str,
    body: SearchIn,
    request: Request,
    x_guest_session: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    s = get_settings()
    ev = live_event(token, db)
    require_session(ev, x_guest_session)
    rate_limit("search-ip", security.client_ip(request), s.rl_search_ip)
    rate_limit("search-event", str(ev.id), s.rl_search_event)

    # Selfie bytes and the embedding live only in this function's memory.
    data = [_decode_frame(f) for f in body.frames]
    body.frames.clear()
    try:
        q = matching.query_embedding(data, liveness=ev.liveness_required)
    except matching.SelfieError as e:
        raise err(422, e.code, e.message)
    finally:
        del data
    matches = matching.search(db, ev.id, q, ev.match_threshold)
    del q

    photos = {p.id: p for p in db.scalars(select(Photo).where(Photo.id.in_([m.photo_id for m in matches]))).all()}
    results = []
    for m in matches:
        p = photos.get(m.photo_id)
        if p is None or p.status != "done":
            continue
        results.append({
            "photo_id": str(p.id),
            "score": round(m.score, 3),
            "thumb_url": storage.presign_get(p.thumb_key),
            "web_url": storage.presign_get(p.web_key),
            "download_url": storage.presign_get(p.original_key, download_name=_download_name(p)),
            "width": p.width,
            "height": p.height,
        })
    return {
        "count": len(results),
        "results": results,
        "download_token": security.download_token(ev.id, [uuid.UUID(r["photo_id"]) for r in results]) if results else None,
    }


def _download_name(p: Photo) -> str:
    base, ext = os.path.splitext(p.filename or "")
    return f"{base or p.id}{ext or '.jpg'}"


@router.get("/{token}/zip")
def download_zip(token: str, d: str = Query(...), db: Session = Depends(get_db)):
    ev = live_event(token, db)
    ids = security.check_download_token(d, ev.id)
    if ids is None:
        raise err(403, "link_expired", "This download link has expired. Take a new selfie to get a fresh one.")
    photos = db.scalars(select(Photo).where(Photo.event_id == ev.id, Photo.id.in_(ids), Photo.status == "done")).all()
    if not photos:
        raise err(404, "not_found", "No photos to download.")
    zs = ZipStream(sized=False)  # photos are already compressed: store, don't deflate
    used: set[str] = set()
    for p in photos:
        name = _download_name(p)
        stem, ext = os.path.splitext(name)
        i = 1
        while name in used:
            i += 1
            name = f"{stem}-{i}{ext}"
        used.add(name)
        zs.add(storage.stream(p.original_key), arcname=name)
    fname = "".join(c for c in ev.name if c.isalnum() or c in " -_").strip() or "photos"
    return StreamingResponse(zs, media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{fname} - my photos.zip"'})


class RemovalIn(BaseModel):
    contact: str = Field(min_length=3, max_length=200)
    message: str = Field(default="", max_length=2000)
    photo_ids: list[uuid.UUID] | None = Field(default=None, max_length=500)


@router.post("/{token}/removal")
def request_removal(token: str, body: RemovalIn, request: Request, db: Session = Depends(get_db)):
    ev = live_event(token, db)
    rate_limit("removal", f"{ev.id}:{security.client_ip(request)}", (5, 3600))
    ids = None
    if body.photo_ids:
        ids = list(db.scalars(select(Photo.id).where(Photo.event_id == ev.id, Photo.id.in_(body.photo_ids))).all())
    db.add(RemovalRequest(event_id=ev.id, contact=body.contact.strip(), message=body.message.strip(),
                          photo_ids=ids or None))
    db.commit()
    return {"ok": True, "contact_email": ev.contact_email}
