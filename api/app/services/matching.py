"""Selfie checks (one face, liveness) and the pgvector search. Nothing here is stored."""
import uuid
from dataclasses import dataclass

import numpy as np
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..config import get_settings
from . import images
from .faces import DetectedFace, get_analyzer, normalize


class SelfieError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


MESSAGES = {
    "no_face": "We couldn't see a face. Hold the phone at arm's length in good light and try again.",
    "multiple_faces": "We can see more than one face. Make sure only you are in the picture.",
    "bad_image": "We couldn't read that picture. Please try again.",
    "liveness_failed": "We couldn't confirm the head turn. Follow the arrows and turn your head a little.",
    "not_same_person": "The pictures didn't all show the same person. Please try again.",
}


def fail(code: str) -> SelfieError:
    return SelfieError(code, MESSAGES[code])


def selfie_face(data: bytes) -> DetectedFace:
    """The one face in a selfie frame. Small background faces are ignored."""
    s = get_settings()
    try:
        img = images.open_image(data)
    except images.BadImage:
        raise fail("bad_image")
    bgr, _ = images.to_bgr(img, max_side=1280)
    min_w = bgr.shape[1] * s.selfie_min_face_frac
    faces = [f for f in get_analyzer().detect(bgr) if f.det_score >= 0.5 and f.width >= min_w]
    del bgr, img
    if not faces:
        raise fail("no_face")
    if len(faces) > 1:
        raise fail("multiple_faces")
    return faces[0]


def query_embedding(frames: list[bytes], liveness: bool) -> np.ndarray:
    s = get_settings()
    faces = [selfie_face(f) for f in frames]
    if liveness:
        if len(faces) < 2:
            raise fail("liveness_failed")
        ref = faces[0].embedding
        if any(float(np.dot(ref, f.embedding)) < s.liveness_same_person for f in faces[1:]):
            raise fail("not_same_person")
        yaws = [f.yaw for f in faces if f.yaw is not None]
        if len(yaws) < 2 or max(yaws) - min(yaws) < s.liveness_min_yaw_delta:
            raise fail("liveness_failed")
    # the most frontal frames give the best embedding; average them
    faces.sort(key=lambda f: abs(f.yaw) if f.yaw is not None else 0)
    best = faces[: max(1, (len(faces) + 1) // 2)]
    return normalize(np.mean([f.embedding for f in best], axis=0))


@dataclass
class Match:
    photo_id: uuid.UUID
    score: float


SEARCH_SQL = text("""
    SELECT photo_id, MAX(1 - (embedding <=> CAST(:q AS vector))) AS score
    FROM faces
    WHERE event_id = :event_id
    GROUP BY photo_id
    HAVING MAX(1 - (embedding <=> CAST(:q AS vector))) >= :threshold
    ORDER BY score DESC
    LIMIT :limit
""")


def search(db: Session, event_id: uuid.UUID, q: np.ndarray, threshold: float, limit: int = 500) -> list[Match]:
    vec = "[" + ",".join(f"{x:.6f}" for x in q.tolist()) + "]"
    rows = db.execute(SEARCH_SQL, {"q": vec, "event_id": event_id, "threshold": threshold, "limit": limit}).all()
    return [Match(r.photo_id, float(r.score)) for r in rows]
