import hashlib
import uuid
from datetime import datetime, timedelta, timezone

import requests
from sqlalchemy import func, select

from app.db import SessionLocal
from app.jobs import expire_events
from app.models import Event, Face, Photo
from app.services import storage

from .conftest import create_event, picture, signup


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def upload(client, event_id, files: dict[str, bytes], put=True, content_type="image/jpeg"):
    """Does what the browser does: ask for URLs, PUT each file, then report completion."""
    r = client.post(f"/api/events/{event_id}/uploads", json={"files": [
        {"name": n, "size": len(b), "type": content_type, "sha256": sha(b)} for n, b in files.items()
    ]})
    assert r.status_code == 200, r.text
    body = r.json()
    if put:
        for u in body["uploads"]:
            resp = requests.put(u["url"], data=files[u["name"]], headers=u["headers"])
            assert resp.status_code == 200, resp.text
    ids = [u["photo_id"] for u in body["uploads"]]
    done = client.post(f"/api/events/{event_id}/uploads/complete", json={"photo_ids": ids}) if ids else None
    return body, done


def test_upload_processes_photos_and_stores_faces(client, fake_model):
    signup(client)
    ev = create_event(client)
    files = {
        "a.jpg": picture([("red", .3, .5, .1), ("green", .7, .5, .1)]),
        "b.jpg": picture([("red", .5, .5, .15)]),
        "c.jpg": picture([]),  # nobody in it
    }
    body, done = upload(client, ev["id"], files)
    assert len(body["uploads"]) == 3
    assert done.json() == {"queued": 3, "missing": []}

    st = client.get(f"/api/events/{ev['id']}/status").json()
    assert st["done"] == 3 and st["failed"] == 0 and st["total"] == 3
    assert st["faces"] == 3

    with SessionLocal() as db:
        photos = {p.filename: p for p in db.scalars(select(Photo)).all()}
        assert photos["a.jpg"].face_count == 2
        assert photos["c.jpg"].face_count == 0
        assert (photos["a.jpg"].width, photos["a.jpg"].height) == (800, 600)
        for p in photos.values():
            assert storage.head(p.web_key) and storage.head(p.thumb_key)
        faces = db.scalars(select(Face).where(Face.photo_id == photos["a.jpg"].id)).all()
        assert all(len(f.embedding) == 512 for f in faces)

    listing = client.get(f"/api/events/{ev['id']}/photos").json()
    assert listing["total"] == 3
    assert all(p["thumb_url"].startswith("http") for p in listing["photos"])


def test_thumbnails_are_small(client):
    signup(client)
    ev = create_event(client)
    upload(client, ev["id"], {"big.jpg": picture([("red", .5, .5, .1)], size=(4000, 3000))})
    with SessionLocal() as db:
        p = db.scalar(select(Photo))
    from PIL import Image
    import io
    thumb = Image.open(io.BytesIO(storage.get_bytes(p.thumb_key)))
    web = Image.open(io.BytesIO(storage.get_bytes(p.web_key)))
    assert max(thumb.size) == 400 and max(web.size) == 1600


def test_duplicates_skipped_and_bad_types_rejected(client):
    signup(client)
    ev = create_event(client)
    img = picture([("red", .5, .5, .1)])
    upload(client, ev["id"], {"one.jpg": img})
    body, _ = upload(client, ev["id"], {"again.jpg": img})
    assert body["uploads"] == [] and body["skipped"][0]["name"] == "again.jpg"

    r = client.post(f"/api/events/{ev['id']}/uploads", json={"files": [
        {"name": "x.gif", "size": 10, "type": "image/gif", "sha256": "0" * 64}]})
    assert r.json()["rejected"][0]["name"] == "x.gif"


def test_file_never_uploaded_is_reported_missing(client):
    signup(client)
    ev = create_event(client)
    body, done = upload(client, ev["id"], {"a.jpg": picture([])}, put=False)
    assert done.json()["queued"] == 0 and done.json()["missing"] == [body["uploads"][0]["photo_id"]]


def test_unreadable_photo_fails_then_retry(client, fake_model):
    signup(client)
    ev = create_event(client)
    upload(client, ev["id"], {"broken.jpg": b"not really a jpeg" * 50})
    st = client.get(f"/api/events/{ev['id']}/status").json()
    assert st["failed"] == 1
    failed = client.get(f"/api/events/{ev['id']}/photos?status=failed").json()["photos"][0]
    assert "readable" in failed["error"]
    assert client.post(f"/api/events/{ev['id']}/photos/retry-failed").json() == {"queued": 1}
    assert client.get(f"/api/events/{ev['id']}/status").json()["failed"] == 1  # still broken, but retried


def test_other_photographers_cannot_see_event(client):
    signup(client, "a@example.com")
    ev = create_event(client)
    client.post("/api/auth/logout")
    signup(client, "b@example.com")
    assert client.get(f"/api/events/{ev['id']}").status_code == 404
    assert client.post(f"/api/events/{ev['id']}/uploads", json={"files": [
        {"name": "a.jpg", "size": 1, "type": "image/jpeg", "sha256": "0" * 64}]}).status_code == 404
    client.cookies.clear()
    assert client.get("/api/events").status_code == 401


def test_delete_photo_removes_faces_and_files(client):
    signup(client)
    ev = create_event(client)
    upload(client, ev["id"], {"a.jpg": picture([("red", .5, .5, .1)])})
    with SessionLocal() as db:
        p = db.scalar(select(Photo))
    assert client.delete(f"/api/events/{ev['id']}/photos/{p.id}").status_code == 200
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Face)) == 0
    assert storage.head(p.original_key) is None and storage.head(p.thumb_key) is None


def test_delete_event_removes_everything(client):
    signup(client)
    ev = create_event(client)
    upload(client, ev["id"], {"a.jpg": picture([("red", .5, .5, .1)])})
    assert client.delete(f"/api/events/{ev['id']}").status_code == 200
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Photo)) == 0
        assert db.scalar(select(func.count()).select_from(Face)) == 0
    assert storage.delete_prefix(storage.event_prefix(ev["id"])) == 0


def test_expired_events_are_deleted(client):
    signup(client)
    keep = create_event(client, name="keep")
    old = create_event(client, name="old")
    upload(client, old["id"], {"a.jpg": picture([("red", .5, .5, .1)])})
    with SessionLocal() as db:
        db.get(Event, uuid.UUID(old["id"])).expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    assert expire_events()["events"] == 1
    with SessionLocal() as db:
        assert db.get(Event, uuid.UUID(old["id"])) is None
        assert db.get(Event, uuid.UUID(keep["id"])) is not None
        assert db.scalar(select(func.count()).select_from(Face)) == 0
    assert storage.delete_prefix(storage.event_prefix(old["id"])) == 0


def test_event_settings_and_qr(client):
    signup(client)
    ev = create_event(client, pin="1234", match_threshold=0.5)
    assert ev["has_pin"] and ev["match_threshold"] == 0.5 and ev["liveness_required"] is True
    assert "/e/" in ev["guest_url"] and len(ev["guest_url"].rsplit("/", 1)[1]) >= 43
    r = client.patch(f"/api/events/{ev['id']}", json={"pin": "", "name": "New name"})
    assert r.json()["has_pin"] is False and r.json()["name"] == "New name"
    assert client.get(f"/api/events/{ev['id']}/qr.png").content[:4] == b"\x89PNG"
    assert b"<svg" in client.get(f"/api/events/{ev['id']}/qr.svg").content
    new = client.post(f"/api/events/{ev['id']}/rotate-token").json()
    assert new["guest_url"] != ev["guest_url"]


def test_photo_list_includes_face_boxes(client):
    signup(client)
    ev = create_event(client)
    upload(client, ev["id"], {"a.jpg": picture([("red", .25, .5, .1), ("green", .75, .5, .1)])})
    p = client.get(f"/api/events/{ev['id']}/photos").json()["photos"][0]
    assert (p["width"], p["height"]) == (800, 600) and len(p["faces"]) == 2
    left = min(p["faces"], key=lambda f: f["bbox"][0])["bbox"]
    assert abs((left[0] + left[2]) / 2 - 200) < 5 and abs((left[1] + left[3]) / 2 - 300) < 5  # red square centre


def test_bulk_delete_photos(client):
    signup(client)
    ev = create_event(client)
    upload(client, ev["id"], {f"{i}.jpg": picture([("red", .1 * (i + 1), .5, .1)]) for i in range(3)})
    with SessionLocal() as db:
        photos = db.scalars(select(Photo).order_by(Photo.filename)).all()
    signup(client, "intruder@example.com")
    other = create_event(client, name="Other")
    assert client.post(f"/api/events/{other['id']}/photos/delete",
                       json={"photo_ids": [str(photos[0].id)]}).json() == {"deleted": 0}  # not theirs
    client.post("/api/auth/login", json={"email": "pro@example.com", "password": "correct horse"})
    r = client.post(f"/api/events/{ev['id']}/photos/delete", json={"photo_ids": [str(p.id) for p in photos[:2]]})
    assert r.json() == {"deleted": 2}
    with SessionLocal() as db:
        assert [p.filename for p in db.scalars(select(Photo)).all()] == ["2.jpg"]
        assert db.scalar(select(func.count()).select_from(Face)) == 1
    assert storage.head(photos[0].original_key) is None and storage.head(photos[2].original_key)
