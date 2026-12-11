"""Create a demo photographer and a sample event, then queue its photos for face processing.

    docker compose exec api python -m app.seed            # sample photos (or ./seed/photos if it has any)
    docker compose exec api python -m app.seed --reset    # delete the demo event first

Put your own JPEGs in ./seed/photos (mounted at /seed/photos) to test with photos of yourself.
Without them, the seed builds ~13 photos from the sample group photo that ships inside the InsightFace
package (a press photo of real people, owned by its copyright holder): enough to check processing and the
admin screens, for local testing only. To test a guest search with your own selfie, use photos of you.
"""
import argparse
import hashlib
import io
import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from PIL import Image, ImageEnhance, ImageOps
from sqlalchemy import select

from .config import get_settings
from .db import SessionLocal
from .models import Event, Photo, User
from .services import security, storage
from .services.jobqueue import queue

DEMO_EMAIL = "demo@example.com"
DEMO_PASSWORD = "eventface-demo"
EVENT_NAME = "Demo event"
SEED_DIR = Path(os.environ.get("SEED_PHOTOS", "/seed/photos"))


def jpeg(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=90)
    return buf.getvalue()


def sample_photos() -> list[tuple[str, bytes]]:
    import insightface.data

    group = Image.fromarray(insightface.data.get_image("t1")[:, :, ::-1])  # 6 people
    w, h = group.size
    out = [("group.jpg", jpeg(group)), ("group-mirrored.jpg", jpeg(ImageOps.mirror(group)))]
    for i, k in enumerate((0.75, 1.25)):
        out.append((f"group-light-{i}.jpg", jpeg(ImageEnhance.Brightness(group).enhance(k))))
    out.append(("group-tilted.jpg", jpeg(group.rotate(6, expand=True, fillcolor=(240, 236, 230)))))
    out.append(("group-bw.jpg", jpeg(ImageOps.grayscale(group))))
    # pairs and threes, enlarged like close-ups
    for i, (a, b) in enumerate(((0, .4), (.3, .7), (.6, 1.0), (0, .55), (.45, 1.0))):
        crop = group.crop((int(a * w), 0, int(b * w), h))
        out.append((f"closeup-{i + 1}.jpg", jpeg(crop.resize((crop.width * 2, crop.height * 2)))))
    for name in ("mask_white", "mask_blue"):  # photos with no faces
        try:
            img = Image.fromarray(insightface.data.get_image(name)[:, :, ::-1])
            out.append((f"{name.lower()}.jpg", jpeg(img)))
        except Exception:
            pass
    return out


def own_photos() -> list[tuple[str, bytes]]:
    if not SEED_DIR.is_dir():
        return []
    files = sorted(p for p in SEED_DIR.iterdir() if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"})
    return [(p.name, p.read_bytes()) for p in files]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true", help="delete the demo event and create it again")
    args = ap.parse_args()

    storage.ensure_bucket()
    photos = own = own_photos()
    source = f"{len(photos)} photos from {SEED_DIR}" if photos else None
    if not photos:
        photos = sample_photos()
        source = f"{len(photos)} sample photos"

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == DEMO_EMAIL))
        if user is None:
            user = User(email=DEMO_EMAIL, password_hash=security.hash_secret(DEMO_PASSWORD), name="Demo Studio")
            db.add(user)
            db.flush()
        ev = db.scalar(select(Event).where(Event.owner_id == user.id, Event.name == EVENT_NAME))
        if ev is not None and args.reset:
            storage.delete_prefix(storage.event_prefix(ev.id))
            db.delete(ev)
            db.flush()
            ev = None
        if ev is None:
            ev = Event(
                owner_id=user.id, name=EVENT_NAME, event_date=date.today() - timedelta(days=2),
                guest_token=security.new_guest_token(), match_threshold=get_settings().default_threshold,
                liveness_required=True, contact_email=DEMO_EMAIL,
                expires_at=datetime.now(timezone.utc) + timedelta(days=get_settings().default_expiry_days),
            )
            db.add(ev)
            db.flush()

        queued = []
        for name, data in photos:
            digest = hashlib.sha256(data).hexdigest()
            if db.scalar(select(Photo.id).where(Photo.event_id == ev.id, Photo.sha256 == digest)):
                continue
            pid = uuid.uuid4()
            key = storage.photo_keys(ev.id, pid)["original"]
            storage.put_bytes(key, data, "image/jpeg" if name.lower().endswith((".jpg", ".jpeg")) else "image/png")
            db.add(Photo(id=pid, event_id=ev.id, original_key=key, filename=name, sha256=digest,
                         bytes=len(data), status="queued"))
            queued.append(pid)
        if ev.cover_key is None and own:  # only your own photos become the cover
            from .services import images
            ev.cover_key = f"{storage.event_prefix(ev.id)}cover.jpg"
            storage.put_bytes(ev.cover_key, images.resized_jpeg(images.open_image(photos[0][1]), 1600))
        db.commit()

        for pid in queued:
            queue().enqueue("app.jobs.process_photo", str(pid))

        url = f"{get_settings().public_web_url.rstrip('/')}/e/{ev.guest_token}"
        print(f"""
Demo event ready ({source}, {len(queued)} newly queued for face processing).

  Photographer login : {get_settings().public_web_url.rstrip('/')}/login
                       {DEMO_EMAIL} / {DEMO_PASSWORD}
  Guest link (QR)    : {url}

The worker processes photos in the background; watch progress on the event page.
""")


if __name__ == "__main__":
    sys.exit(main())
