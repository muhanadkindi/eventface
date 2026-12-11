import base64
import io
import zipfile

import pytest
from sqlalchemy import func, select, text

from app.db import SessionLocal
from app.models import Event, Face, Photo, RemovalRequest

from .conftest import create_event, picture, signup
from .test_upload_pipeline import upload


def b64(img: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(img).decode()


def selfie(colour="red", x=.5, extra=None) -> bytes:
    faces = [(colour, x, .5, .3)] + (extra or [])
    return picture(faces, size=(640, 480))


def live_frames(colour="red", other_colour=None) -> list[str]:
    """Straight, turned left, turned right."""
    return [b64(selfie(colour, .5)), b64(selfie(other_colour or colour, .3)), b64(selfie(colour, .7))]


@pytest.fixture
def event(client):
    """An event with 5 photos: red appears in 3 (one big, one small, one with green), orange (looks a bit
    like red) in 1, blue in 1."""
    signup(client)
    ev = create_event(client)
    upload(client, ev["id"], {
        "red-alone.jpg": picture([("red", .5, .5, .2)]),
        "red-green.jpg": picture([("red", .3, .5, .1), ("green", .7, .5, .1)]),
        "red-small.jpg": picture([("red", .8, .2, .06)]),
        "orange.jpg": picture([("orange", .5, .5, .2)]),
        "blue.jpg": picture([("blue", .5, .5, .2)]),
    })
    client.cookies.clear()  # guests have no account
    token = ev["guest_url"].rsplit("/", 1)[1]
    return {**ev, "token": token}


def session(client, token, **kw) -> dict:
    r = client.post(f"/api/g/{token}/session", json={"consent": True, **kw})
    assert r.status_code == 200, r.text
    return {"X-Guest-Session": r.json()["session"]}


def search(client, token, frames, headers, ip="10.0.0.1"):
    return client.post(f"/api/g/{token}/search", json={"frames": frames},
                       headers={**headers, "X-Forwarded-For": ip})


def filenames(client, results) -> list[str]:
    with SessionLocal() as db:
        names = {str(p.id): p.filename for p in db.scalars(select(Photo)).all()}
    return [names[r["photo_id"]] for r in results]


def test_finds_only_my_photos_sorted_by_confidence(client, event):
    h = session(client, event["token"])
    r = search(client, event["token"], live_frames("red"), h)
    assert r.status_code == 200, r.text
    body = r.json()
    names = filenames(client, body["results"])
    assert set(names) == {"red-alone.jpg", "red-green.jpg", "red-small.jpg", "orange.jpg"}  # orange ≈ 0.55
    scores = [x["score"] for x in body["results"]]
    assert scores == sorted(scores, reverse=True)
    assert names[-1] == "orange.jpg" and 0.45 <= scores[-1] < 0.7
    assert all(x["thumb_url"] and x["download_url"] and "X-Amz-Signature" in x["thumb_url"] for x in body["results"])
    assert body["download_token"]


def test_threshold_is_per_event(client, event):
    with SessionLocal() as db:
        db.scalar(select(Event)).match_threshold = 0.7
        db.commit()
    h = session(client, event["token"])
    names = filenames(client, search(client, event["token"], live_frames("red"), h).json()["results"])
    assert "orange.jpg" not in names and len(names) == 3


def test_no_match_returns_empty(client, event):
    h = session(client, event["token"])
    r = search(client, event["token"], live_frames("purple"), h)
    assert r.status_code == 200 and r.json() == {"count": 0, "results": [], "download_token": None}


def test_other_events_photos_never_returned(client, event):
    signup(client, "other@example.com")
    other = create_event(client, name="Another wedding")
    upload(client, other["id"], {"red-elsewhere.jpg": picture([("red", .5, .5, .3)])})
    client.cookies.clear()
    h = session(client, event["token"])
    names = filenames(client, search(client, event["token"], live_frames("red"), h).json()["results"])
    assert "red-elsewhere.jpg" not in names


def test_no_face_and_two_faces_ask_for_retake(client, event):
    h = session(client, event["token"])
    empty = b64(picture([], size=(640, 480)))
    r = search(client, event["token"], [empty] * 3, h)
    assert r.status_code == 422 and r.json()["code"] == "no_face"

    two = b64(selfie("red", .3, extra=[("green", .75, .5, .25)]))
    r = search(client, event["token"], [two] * 3, h)
    assert r.status_code == 422 and r.json()["code"] == "multiple_faces"


def test_small_background_face_is_ignored(client, event):
    h = session(client, event["token"])
    frames = [b64(selfie("red", x, extra=[("blue", .95, .1, .03)])) for x in (.5, .3, .7)]
    r = search(client, event["token"], frames, h)
    assert r.status_code == 200 and r.json()["count"] == 4


def test_liveness_needs_a_head_turn(client, event):
    h = session(client, event["token"])
    still = [b64(selfie("red", .5))] * 3
    r = search(client, event["token"], still, h)
    assert r.status_code == 422 and r.json()["code"] == "liveness_failed"
    r = search(client, event["token"], [b64(selfie("red"))], h)
    assert r.status_code == 422 and r.json()["code"] == "liveness_failed"


def test_liveness_frames_must_be_same_person(client, event):
    h = session(client, event["token"])
    r = search(client, event["token"], live_frames("red", other_colour="blue"), h)
    assert r.status_code == 422 and r.json()["code"] == "not_same_person"


def test_liveness_off_allows_single_frame(client, event):
    with SessionLocal() as db:
        db.scalar(select(Event)).liveness_required = False
        db.commit()
    h = session(client, event["token"])
    r = search(client, event["token"], [b64(selfie("blue"))], h)
    assert r.status_code == 200 and filenames(client, r.json()["results"]) == ["blue.jpg"]


def test_session_consent_and_pin(client, event):
    t = event["token"]
    assert client.post(f"/api/g/{t}/search", json={"frames": live_frames()}).status_code == 401
    assert client.post(f"/api/g/{t}/session", json={"consent": False}).status_code == 422

    with SessionLocal() as db:
        from app.services.security import hash_secret
        db.scalar(select(Event)).pin_hash = hash_secret("4321")
        db.commit()
    assert client.get(f"/api/g/{t}").json()["needs_pin"] is True
    assert client.post(f"/api/g/{t}/session", json={"consent": True, "pin": "0000"}).status_code == 403
    session(client, t, pin="4321")
    for _ in range(4):
        client.post(f"/api/g/{t}/session", json={"consent": True, "pin": "0000"})
    assert client.post(f"/api/g/{t}/session", json={"consent": True, "pin": "4321"}).status_code == 429


def test_session_is_bound_to_its_event(client, event):
    signup(client, "x@example.com")
    other = create_event(client, name="Other")
    client.cookies.clear()
    h_other = session(client, other["guest_url"].rsplit("/", 1)[1])
    assert search(client, event["token"], live_frames(), h_other).status_code == 401


def test_bad_token_and_expired_event(client, event):
    assert client.get("/api/g/not-a-real-token").status_code == 404
    with SessionLocal() as db:
        db.execute(text("UPDATE events SET expires_at = now() - interval '1 minute'"))
        db.commit()
    assert client.get(f"/api/g/{event['token']}").status_code == 404


def test_rate_limit_per_ip_and_per_event(client, event):
    h = session(client, event["token"])
    frames = live_frames("purple")
    for _ in range(10):
        assert search(client, event["token"], frames, h, ip="1.1.1.1").status_code == 200
    r = search(client, event["token"], frames, h, ip="1.1.1.1")
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0
    assert search(client, event["token"], frames, h, ip="2.2.2.2").status_code == 200

    from app.config import get_settings
    s = get_settings()
    old = s.rl_search_event
    s.rl_search_event = (11, 3600)  # 11 searches reached the event counter (the IP-blocked one did not)
    try:
        assert search(client, event["token"], frames, h, ip="3.3.3.3").status_code == 429  # 12th for the event
    finally:
        s.rl_search_event = old


def test_selfie_is_never_stored(client, event, tmp_path, monkeypatch):
    import tempfile
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    def counts():
        with SessionLocal() as db:
            return [db.scalar(select(func.count()).select_from(m)) for m in (Face, Photo, Event, RemovalRequest)]

    from app.services import storage

    def objects():
        return sum(len(p.get("Contents", [])) for p in storage.client().get_paginator("list_objects_v2")
                   .paginate(Bucket=storage.bucket()))

    before, objs = counts(), objects()
    h = session(client, event["token"])
    big = [b64(picture([("red", x, .5, .3)], size=(2400, 1800))) for x in (.5, .3, .7)]  # > 1 MB frames
    assert search(client, event["token"], big, h).status_code == 200
    assert counts() == before and objects() == objs
    assert list(tmp_path.iterdir()) == []  # nothing spooled to disk


def test_download_all_zip(client, event):
    h = session(client, event["token"])
    body = search(client, event["token"], live_frames("red"), h).json()
    r = client.get(f"/api/g/{event['token']}/zip", params={"d": body["download_token"]})
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert sorted(names) == sorted(filenames(client, body["results"]))

    assert client.get(f"/api/g/{event['token']}/zip", params={"d": "forged"}).status_code == 403


def test_download_token_only_works_for_its_event(client, event):
    h = session(client, event["token"])
    tok = search(client, event["token"], live_frames("red"), h).json()["download_token"]
    signup(client, "y@example.com")
    other = create_event(client, name="Other")
    client.cookies.clear()
    other_token = other["guest_url"].rsplit("/", 1)[1]
    assert client.get(f"/api/g/{other_token}/zip", params={"d": tok}).status_code == 403


def test_guest_can_request_removal(client, event):
    h = session(client, event["token"])
    results = search(client, event["token"], live_frames("red"), h).json()["results"]
    r = client.post(f"/api/g/{event['token']}/removal",
                    json={"contact": "guest@example.com", "message": "Please remove these",
                          "photo_ids": [results[0]["photo_id"]]})
    assert r.status_code == 200
    with SessionLocal() as db:
        req = db.scalar(select(RemovalRequest))
        assert req.contact == "guest@example.com" and len(req.photo_ids) == 1
