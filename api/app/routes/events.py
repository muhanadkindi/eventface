"""Photographer (admin) endpoints: events, uploads, photos, QR, removal requests."""
import io
import uuid
from datetime import date, datetime, timedelta, timezone

import qrcode
import qrcode.image.svg
from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..deps import current_user, err, owned_event
from ..models import Event, Face, Photo, RemovalRequest, User
from ..services import images, security, storage
from ..services.jobqueue import queue

router = APIRouter(prefix="/api/events", tags=["events"])

ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp"}


def guest_url(ev: Event) -> str:
    return f"{get_settings().public_web_url.rstrip('/')}/e/{ev.guest_token}"


def event_out(ev: Event, db: Session | None = None) -> dict:
    out = {
        "id": str(ev.id),
        "name": ev.name,
        "event_date": ev.event_date.isoformat() if ev.event_date else None,
        "cover_url": storage.presign_get(ev.cover_key) if ev.cover_key else None,
        "has_pin": ev.pin_hash is not None,
        "match_threshold": ev.match_threshold,
        "liveness_required": ev.liveness_required,
        "contact_email": ev.contact_email,
        "expires_at": ev.expires_at.isoformat(),
        "created_at": ev.created_at.isoformat() if ev.created_at else None,
        "guest_url": guest_url(ev),
    }
    if db is not None:
        out["stats"] = event_stats(db, ev.id)
    return out


def event_stats(db: Session, event_id: uuid.UUID) -> dict:
    rows = db.execute(
        select(Photo.status, func.count()).where(Photo.event_id == event_id).group_by(Photo.status)
    ).all()
    counts = {s: 0 for s in ("uploading", "queued", "processing", "done", "failed")}
    counts.update({s: n for s, n in rows})
    counts["total"] = sum(n for s, n in rows if s != "uploading")
    counts["faces"] = db.scalar(select(func.count()).select_from(Face).where(Face.event_id == event_id)) or 0
    counts["open_removals"] = db.scalar(
        select(func.count()).select_from(RemovalRequest)
        .where(RemovalRequest.event_id == event_id, RemovalRequest.status == "open")
    ) or 0
    return counts


class EventIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    event_date: date | None = None
    pin: str | None = Field(default=None, pattern=r"^\d{4,8}$")
    match_threshold: float | None = Field(default=None, ge=0.2, le=0.9)  # None = DEFAULT_THRESHOLD
    liveness_required: bool = True
    contact_email: str | None = Field(default=None, max_length=200)
    expires_in_days: int | None = Field(default=None, ge=1, le=365)  # None = DEFAULT_EXPIRY_DAYS


class EventPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    event_date: date | None = None
    pin: str | None = Field(default=None, pattern=r"^(\d{4,8})?$")  # "" removes the PIN
    match_threshold: float | None = Field(default=None, ge=0.2, le=0.9)
    liveness_required: bool | None = None
    contact_email: str | None = Field(default=None, max_length=200)
    expires_at: datetime | None = None


@router.get("")
def list_events(user: User = Depends(current_user), db: Session = Depends(get_db)):
    evs = db.scalars(select(Event).where(Event.owner_id == user.id).order_by(Event.created_at.desc())).all()
    return [event_out(e, db) for e in evs]


@router.post("")
def create_event(body: EventIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = get_settings()
    ev = Event(
        owner_id=user.id,
        name=body.name.strip(),
        event_date=body.event_date,
        guest_token=security.new_guest_token(),
        pin_hash=security.hash_secret(body.pin) if body.pin else None,
        match_threshold=body.match_threshold if body.match_threshold is not None else s.default_threshold,
        liveness_required=body.liveness_required,
        contact_email=(body.contact_email or user.email).strip(),
        expires_at=datetime.now(timezone.utc) + timedelta(days=body.expires_in_days or s.default_expiry_days),
    )
    db.add(ev)
    db.commit()
    return event_out(ev, db)


@router.get("/{event_id}")
def get_event(ev: Event = Depends(owned_event), db: Session = Depends(get_db)):
    return event_out(ev, db)


@router.patch("/{event_id}")
def patch_event(body: EventPatch, ev: Event = Depends(owned_event), db: Session = Depends(get_db)):
    data = body.model_dump(exclude_unset=True)
    if "pin" in data:
        pin = data.pop("pin")
        ev.pin_hash = security.hash_secret(pin) if pin else None
    if "expires_at" in data:
        exp = data.pop("expires_at")
        if exp is not None:
            exp = exp if exp.tzinfo else exp.replace(tzinfo=timezone.utc)
            if exp > datetime.now(timezone.utc) + timedelta(days=365):
                raise err(422, "expiry_too_far", "Events can be kept for at most a year.")
            ev.expires_at = exp
    for k, v in data.items():
        if k == "name" and v is None:
            continue
        setattr(ev, k, v.strip() if isinstance(v, str) else v)
    db.commit()
    return event_out(ev, db)


@router.post("/{event_id}/rotate-token")
def rotate_token(ev: Event = Depends(owned_event), db: Session = Depends(get_db)):
    """New QR code; the old one stops working."""
    ev.guest_token = security.new_guest_token()
    db.commit()
    return event_out(ev, db)


@router.delete("/{event_id}")
def delete_event(ev: Event = Depends(owned_event), db: Session = Depends(get_db)):
    eid = str(ev.id)
    db.delete(ev)
    db.commit()
    try:
        queue().enqueue("app.jobs.delete_event_files", eid)
    except Exception:  # Redis down: delete inline
        storage.delete_prefix(storage.event_prefix(eid))
    return {"ok": True}


@router.post("/{event_id}/cover")
async def upload_cover(file: UploadFile = File(...), ev: Event = Depends(owned_event), db: Session = Depends(get_db)):
    data = await file.read(20 * 1024 * 1024 + 1)
    if len(data) > 20 * 1024 * 1024:
        raise err(413, "too_large", "Cover image must be under 20 MB.")
    try:
        img = images.open_image(data)
    except images.BadImage:
        raise err(422, "bad_image", "That file isn't an image we can read.")
    key = f"{storage.event_prefix(ev.id)}cover-{uuid.uuid4().hex[:8]}.jpg"
    storage.put_bytes(key, images.resized_jpeg(img, 1600))
    old = ev.cover_key
    ev.cover_key = key
    db.commit()
    if old:
        storage.delete_keys([old])
    return event_out(ev, db)


# ---- QR -------------------------------------------------------------------------------------------

@router.get("/{event_id}/qr.{fmt}")
def qr(fmt: str, ev: Event = Depends(owned_event)):
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=16, border=2)
    q.add_data(guest_url(ev))
    q.make(fit=True)
    buf = io.BytesIO()
    if fmt == "svg":
        q.make_image(image_factory=qrcode.image.svg.SvgPathImage).save(buf)
        return Response(buf.getvalue(), media_type="image/svg+xml",
                        headers={"Content-Disposition": 'attachment; filename="eventface-qr.svg"'})
    if fmt == "png":
        q.make_image(fill_color="black", back_color="white").save(buf, format="PNG")
        return Response(buf.getvalue(), media_type="image/png")
    raise err(404, "not_found", "Use qr.png or qr.svg.")


# ---- uploads --------------------------------------------------------------------------------------

class UploadFileIn(BaseModel):
    name: str = Field(max_length=300)
    size: int = Field(gt=0)
    type: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class UploadIn(BaseModel):
    files: list[UploadFileIn] = Field(min_length=1)


@router.post("/{event_id}/uploads")
def start_uploads(body: UploadIn, ev: Event = Depends(owned_event), db: Session = Depends(get_db)):
    """Returns a presigned PUT URL per new file. Files already in the event (same sha256) are skipped."""
    s = get_settings()
    if len(body.files) > s.upload_batch:
        raise err(422, "batch_too_large", f"Send at most {s.upload_batch} files per request.")
    out, skipped, rejected = [], [], []
    for f in body.files:
        if f.type not in ALLOWED_TYPES:
            rejected.append({"name": f.name, "reason": "Only JPEG, PNG or WebP photos."})
            continue
        if f.size > s.max_upload_mb * 1024 * 1024:
            rejected.append({"name": f.name, "reason": f"Larger than {s.max_upload_mb} MB."})
            continue
        existing = db.scalar(select(Photo).where(Photo.event_id == ev.id, Photo.sha256 == f.sha256))
        if existing is not None and existing.status != "uploading":
            skipped.append({"name": f.name, "photo_id": str(existing.id)})
            continue
        if existing is None:
            pid = uuid.uuid4()
            existing = Photo(id=pid, event_id=ev.id, original_key=storage.photo_keys(ev.id, pid)["original"],
                             filename=f.name, sha256=f.sha256, bytes=f.size, status="uploading")
            db.add(existing)
            try:
                db.flush()
            except IntegrityError:  # same file twice in one batch
                db.rollback()
                skipped.append({"name": f.name})
                continue
        out.append({
            "name": f.name,
            "photo_id": str(existing.id),
            "url": storage.presign_put(existing.original_key, f.type),
            "headers": {"Content-Type": f.type},
        })
    db.commit()
    return {"uploads": out, "skipped": skipped, "rejected": rejected}


class CompleteIn(BaseModel):
    photo_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)


@router.post("/{event_id}/uploads/complete")
def complete_uploads(body: CompleteIn, ev: Event = Depends(owned_event), db: Session = Depends(get_db)):
    """The browser finished PUTting these files; queue them for processing."""
    photos = db.scalars(select(Photo).where(Photo.event_id == ev.id, Photo.id.in_(body.photo_ids))).all()
    queued, missing = [], []
    for p in photos:
        if p.status != "uploading":
            continue
        if storage.head(p.original_key) is None:
            missing.append(str(p.id))
            continue
        p.status = "queued"
        queued.append(p)
    db.commit()
    for p in queued:
        queue().enqueue("app.jobs.process_photo", str(p.id), job_id=f"photo-{p.id}-{uuid.uuid4().hex[:6]}")
    return {"queued": len(queued), "missing": missing}


@router.post("/{event_id}/photos/retry-failed")
def retry_failed(ev: Event = Depends(owned_event), db: Session = Depends(get_db)):
    ids = db.scalars(select(Photo.id).where(Photo.event_id == ev.id, Photo.status == "failed")).all()
    db.execute(update(Photo).where(Photo.id.in_(ids)).values(status="queued", error=None))
    db.commit()
    for pid in ids:
        queue().enqueue("app.jobs.process_photo", str(pid))
    return {"queued": len(ids)}


@router.get("/{event_id}/status")
def status(ev: Event = Depends(owned_event), db: Session = Depends(get_db)):
    return event_stats(db, ev.id)


@router.get("/{event_id}/photos")
def list_photos(
    ev: Event = Depends(owned_event), db: Session = Depends(get_db),
    status: str | None = None, page: int = Query(1, ge=1), per_page: int = Query(60, ge=1, le=200),
):
    q = select(Photo).where(Photo.event_id == ev.id, Photo.status != "uploading")
    if status:
        q = q.where(Photo.status == status)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    rows = db.scalars(q.order_by(Photo.taken_at.asc().nulls_last(), Photo.created_at.asc())
                      .offset((page - 1) * per_page).limit(per_page)).all()
    faces: dict[uuid.UUID, list[dict]] = {}
    if rows:
        for f in db.execute(select(Face.photo_id, Face.bbox, Face.det_score)
                            .where(Face.photo_id.in_([p.id for p in rows]))).all():
            faces.setdefault(f.photo_id, []).append({"bbox": f.bbox, "score": round(f.det_score, 3)})
    return {
        "total": total,
        "page": page,
        "photos": [{
            "id": str(p.id),
            "filename": p.filename,
            "status": p.status,
            "face_count": p.face_count,
            "error": p.error,
            "thumb_url": storage.presign_get(p.thumb_key) if p.thumb_key else None,
            "web_url": storage.presign_get(p.web_key) if p.web_key else None,
            "width": p.width,
            "height": p.height,
            # boxes are [x1, y1, x2, y2] in the photo's own pixels (after EXIF rotation)
            "faces": faces.get(p.id, []),
        } for p in rows],
    }


@router.delete("/{event_id}/photos/{photo_id}")
def delete_photo(photo_id: uuid.UUID, ev: Event = Depends(owned_event), db: Session = Depends(get_db)):
    p = db.get(Photo, photo_id)
    if p is None or p.event_id != ev.id:
        raise err(404, "not_found", "Photo not found.")
    keys = [p.original_key, p.web_key, p.thumb_key]
    db.delete(p)  # faces cascade
    db.commit()
    storage.delete_keys(keys)
    return {"ok": True}


class BulkDeleteIn(BaseModel):
    photo_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)


@router.post("/{event_id}/photos/delete")
def delete_photos(body: BulkDeleteIn, ev: Event = Depends(owned_event), db: Session = Depends(get_db)):
    """Delete several photos at once. Ids from other events are ignored."""
    photos = db.scalars(select(Photo).where(Photo.event_id == ev.id, Photo.id.in_(body.photo_ids))).all()
    keys = [k for p in photos for k in (p.original_key, p.web_key, p.thumb_key)]
    for p in photos:
        db.delete(p)  # faces cascade
    db.commit()
    storage.delete_keys(keys)
    return {"deleted": len(photos)}


# ---- removal requests -----------------------------------------------------------------------------

@router.get("/{event_id}/removal-requests")
def removal_requests(ev: Event = Depends(owned_event), db: Session = Depends(get_db)):
    rows = db.scalars(select(RemovalRequest).where(RemovalRequest.event_id == ev.id)
                      .order_by(RemovalRequest.created_at.desc())).all()
    out = []
    for r in rows:
        photos = []
        if r.photo_ids:
            for p in db.scalars(select(Photo).where(Photo.id.in_(r.photo_ids), Photo.event_id == ev.id)).all():
                photos.append({"id": str(p.id), "thumb_url": storage.presign_get(p.thumb_key) if p.thumb_key else None})
        out.append({"id": str(r.id), "contact": r.contact, "message": r.message, "status": r.status,
                    "created_at": r.created_at.isoformat(), "photos": photos})
    return out


class RemovalPatch(BaseModel):
    status: str = Field(pattern=r"^(open|done|dismissed)$")


@router.patch("/{event_id}/removal-requests/{req_id}")
def patch_removal(req_id: uuid.UUID, body: RemovalPatch, ev: Event = Depends(owned_event),
                  db: Session = Depends(get_db)):
    r = db.get(RemovalRequest, req_id)
    if r is None or r.event_id != ev.id:
        raise err(404, "not_found", "Request not found.")
    r.status = body.status
    db.commit()
    return {"ok": True}
