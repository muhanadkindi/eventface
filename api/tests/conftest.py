"""Test setup: real Postgres (pgvector), in-memory S3 (moto), fakeredis with jobs run inline,
and a fake face model so tests are fast and deterministic.

The fake model treats each solid coloured square in an image as a face. The colour picks the person
(its embedding), the square's horizontal position sets the head yaw (for liveness).
Set TEST_DATABASE_URL to point at a Postgres with pgvector; the database is reset for every run.
"""
import io
import os

import numpy as np
import pytest

TEST_DB = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://eventface:eventface@localhost:5432/eventface_test")
os.environ["DATABASE_URL"] = TEST_DB
os.environ["S3_ENDPOINT"] = ""
os.environ["S3_PUBLIC_ENDPOINT"] = ""
os.environ["SECRET_KEY"] = "test-secret"
os.environ["TRUST_PROXY"] = "true"

import fakeredis  # noqa: E402
from moto import mock_aws  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402
from rq import Queue  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from app.services.faces import DetectedFace, normalize, set_analyzer  # noqa: E402

PALETTE = {
    "red": (220, 30, 30),
    "green": (30, 180, 60),
    "blue": (30, 60, 220),
    "orange": (240, 140, 20),
    "purple": (140, 40, 200),
}


def _rand_unit(seed: int) -> np.ndarray:
    return normalize(np.random.default_rng(seed).standard_normal(512))


def make_embeddings() -> dict[str, np.ndarray]:
    """red/green/blue are three different people. orange looks a bit like red (~0.55), purple is far."""
    e = {name: _rand_unit(i) for i, name in enumerate(PALETTE)}
    noise = _rand_unit(99)
    e["orange"] = normalize(0.55 * e["red"] + np.sqrt(1 - 0.55 ** 2) * noise)
    return e


class FakeAnalyzer:
    def __init__(self, embeddings: dict[str, np.ndarray]):
        self.embeddings = embeddings
        self.calls = 0

    def detect(self, bgr: np.ndarray) -> list[DetectedFace]:
        self.calls += 1
        rgb = bgr[:, :, ::-1].astype(np.int16)
        h, w = rgb.shape[:2]
        out = []
        for name, colour in PALETTE.items():
            mask = (np.abs(rgb - np.array(colour)).sum(axis=2) < 60)
            if mask.sum() < 50:
                continue
            ys, xs = np.nonzero(mask)
            x1, x2, y1, y2 = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
            cx = (x1 + x2) / 2 / w
            out.append(DetectedFace(bbox=(x1, y1, x2, y2), det_score=0.99,
                                    embedding=self.embeddings[name], yaw=(cx - 0.5) * 60))
        return out


def picture(faces: list[tuple[str, float, float, float]], size=(800, 600), fmt="JPEG") -> bytes:
    """faces: (colour, centre x 0..1, centre y 0..1, width fraction)."""
    img = Image.new("RGB", size, (250, 250, 250))
    d = ImageDraw.Draw(img)
    for name, cx, cy, wf in faces:
        half = wf * size[0] / 2
        d.rectangle([cx * size[0] - half, cy * size[1] - half, cx * size[0] + half, cy * size[1] + half],
                    fill=PALETTE[name])
    buf = io.BytesIO()
    img.save(buf, fmt, quality=92)
    return buf.getvalue()


@pytest.fixture(scope="session")
def database():
    from sqlalchemy.engine import make_url

    url = make_url(TEST_DB)
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)'))
            c.execute(text(f'CREATE DATABASE "{url.database}"'))
    except Exception as e:  # pragma: no cover
        pytest.skip(f"Postgres not reachable at {TEST_DB}: {e}")
    from alembic import command
    from alembic.config import Config

    here = os.path.dirname(os.path.dirname(__file__))
    cfg = Config(os.path.join(here, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(here, "alembic"))
    command.upgrade(cfg, "head")
    yield


@pytest.fixture
def fake_model():
    a = FakeAnalyzer(make_embeddings())
    set_analyzer(a)
    yield a
    set_analyzer(None)


@pytest.fixture
def env(database, fake_model):
    from app.db import engine
    from app.services import jobqueue, storage

    with engine.begin() as c:
        c.execute(text("TRUNCATE users, events, photos, faces, removal_requests CASCADE"))
    r = fakeredis.FakeRedis()
    jobqueue.configure(r, Queue("photos", connection=r, is_async=False))
    with mock_aws():
        storage.reset_clients()
        storage.ensure_bucket()
        yield
        storage.reset_clients()


@pytest.fixture
def client(env):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


def signup(client, email="pro@example.com"):
    r = client.post("/api/auth/signup", json={"email": email, "password": "correct horse", "name": "Pro"})
    assert r.status_code == 200, r.text
    return r.json()


def create_event(client, **kw):
    body = {"name": "Sara & Omar", "event_date": "2026-12-01", **kw}
    r = client.post("/api/events", json=body)
    assert r.status_code == 200, r.text
    return r.json()
