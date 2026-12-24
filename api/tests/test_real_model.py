"""End-to-end with the real models. Skipped for any model that isn't downloaded: set INSIGHTFACE_HOME to a
folder that has models/buffalo_l and/or models/auraface, and run `pytest -m slow`."""
import base64
import io
import os

import numpy as np
import pytest
from PIL import Image

pytestmark = pytest.mark.slow

MODEL_HOME = os.environ.get("INSIGHTFACE_HOME")


@pytest.fixture(params=["buffalo_l", "auraface"])
def real_model(request, monkeypatch):
    if not MODEL_HOME or not os.path.isdir(os.path.join(MODEL_HOME, "models", request.param)):
        pytest.skip(f"{request.param} not available (set INSIGHTFACE_HOME)")
    from app.config import get_settings
    from app.services.faces import build_analyzer, set_analyzer

    monkeypatch.setattr(get_settings(), "insightface_home", MODEL_HOME)
    a = build_analyzer(request.param)
    set_analyzer(a)
    yield a
    set_analyzer(None)


def jpeg(arr_rgb: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(arr_rgb).save(buf, "JPEG", quality=92)
    return buf.getvalue()


def test_real_selfie_finds_the_right_photos(client, real_model):
    import insightface.data

    from .conftest import create_event, signup
    from .test_upload_pipeline import upload

    group = insightface.data.get_image("t1")[:, :, ::-1]  # BGR -> RGB; 6 people
    faces = sorted(real_model.detect(group[:, :, ::-1].copy()), key=lambda f: f.bbox[0])
    target = faces[0]
    x1, y1, x2, y2 = target.bbox
    w, h = x2 - x1, y2 - y1
    crop = group[max(0, y1 - h): y2 + h, max(0, x1 - w): x2 + w]  # the "selfie": one person, close up
    others = group.copy()
    others[max(0, y1 - h // 2): y2 + h // 2, max(0, x1 - w // 2): x2 + w // 2] = 0  # target blacked out

    signup(client)
    ev = create_event(client, liveness_required=False)
    upload(client, ev["id"], {
        "group.jpg": jpeg(group),
        "group-mirrored.jpg": jpeg(group[:, ::-1].copy()),
        "without-target.jpg": jpeg(others),
    })
    st = client.get(f"/api/events/{ev['id']}/status").json()
    assert st["done"] == 3 and st["faces"] >= 16

    client.cookies.clear()
    token = ev["guest_url"].rsplit("/", 1)[1]
    sess = client.post(f"/api/g/{token}/session", json={"consent": True}).json()["session"]
    big = np.asarray(Image.fromarray(crop).resize((crop.shape[1] * 3, crop.shape[0] * 3)))
    r = client.post(f"/api/g/{token}/search", headers={"X-Guest-Session": sess},
                    json={"frames": [base64.b64encode(jpeg(big)).decode()]})
    assert r.status_code == 200, r.text
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import Photo
    with SessionLocal() as db:
        names = {str(p.id): p.filename for p in db.scalars(select(Photo)).all()}
    found = [names[x["photo_id"]] for x in r.json()["results"]]
    assert set(found) == {"group.jpg", "group-mirrored.jpg"}, r.json()
    assert r.json()["results"][0]["score"] > 0.6
