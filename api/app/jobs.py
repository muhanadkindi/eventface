"""Background jobs run by the RQ worker."""
import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select

from .config import get_settings
from .db import SessionLocal
from .models import Event, Face, Photo
from .services import images, storage
from .services.faces import get_analyzer

log = logging.getLogger("eventface.jobs")


def process_photo(photo_id: str) -> str:
    """Make web + thumb copies, detect faces, store embeddings. Safe to run again."""
    s = get_settings()
    with SessionLocal() as db:
        photo = db.get(Photo, uuid.UUID(photo_id))
        if photo is None:
            return "gone"
        photo.status, photo.error = "processing", None
        db.commit()
        try:
            data = storage.get_bytes(photo.original_key)
            img = images.open_image(data)
            photo.width, photo.height = img.size
            photo.bytes = len(data)
            photo.taken_at = images.taken_at(data)
            keys = storage.photo_keys(photo.event_id, photo.id)
            storage.put_bytes(keys["web"], images.resized_jpeg(img, images.WEB_SIZE))
            storage.put_bytes(keys["thumb"], images.resized_jpeg(img, images.THUMB_SIZE, quality=78))
            photo.web_key, photo.thumb_key = keys["web"], keys["thumb"]

            bgr, back = images.to_bgr(img)
            found = [
                f for f in get_analyzer().detect(bgr)
                if f.det_score >= s.min_det_score and f.width * back >= s.min_face_px
            ]
            db.execute(delete(Face).where(Face.photo_id == photo.id))
            for f in found:
                db.add(Face(
                    photo_id=photo.id,
                    event_id=photo.event_id,
                    bbox=[int(c * back) for c in f.bbox],
                    det_score=f.det_score,
                    embedding=f.embedding,
                ))
            photo.face_count = len(found)
            photo.status = "done"
            db.commit()
            return "done"
        except Exception as e:  # keep the worker alive; the admin can retry failed photos
            db.rollback()
            log.exception("photo %s failed", photo_id)
            photo = db.get(Photo, uuid.UUID(photo_id))
            if photo is not None:
                photo.status = "failed"
                photo.error = (str(e) or e.__class__.__name__)[:500]
                db.commit()
            return "failed"


def delete_event_files(event_id: str) -> int:
    return storage.delete_prefix(storage.event_prefix(event_id))


def expire_events(now: datetime | None = None) -> dict:
    """Delete expired events (photos, embeddings, files) and uploads that never finished."""
    now = now or datetime.now(timezone.utc)
    out = {"events": 0, "stale_uploads": 0}
    with SessionLocal() as db:
        expired = db.scalars(select(Event).where(Event.expires_at <= now)).all()
        for ev in expired:
            storage.delete_prefix(storage.event_prefix(ev.id))
            db.delete(ev)  # cascades to photos, faces, removal requests
            out["events"] += 1
        stale = db.scalars(
            select(Photo).where(Photo.status == "uploading", Photo.created_at < now - timedelta(hours=24))
        ).all()
        for p in stale:
            storage.delete_keys([p.original_key])
            db.delete(p)
            out["stale_uploads"] += 1
        db.commit()
    if out["events"] or out["stale_uploads"]:
        log.info("expiry sweep: %s", out)
    return out
