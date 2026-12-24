"""Face detection + embeddings behind one interface, so the model can be swapped.

FACE_MODEL picks the model:
- buffalo_l (default): InsightFace detector + ArcFace embeddings + 3D landmarks for head pose. Its pretrained
  weights are licensed for non-commercial research use; see README.
- auraface: YuNet + AuraFace, both licensed for commercial use (auraface.py).
Both give 512-d embeddings, but they can't be compared with each other: run `python -m app.reindex` after a switch.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from ..config import get_settings


@dataclass
class DetectedFace:
    bbox: tuple[int, int, int, int]  # x1, y1, x2, y2 in the analysed image
    det_score: float
    embedding: np.ndarray  # L2-normalised float32, shape (512,)
    yaw: float | None = None  # degrees, + = turned one way, - = the other

    @property
    def width(self) -> int:
        return self.bbox[2] - self.bbox[0]


class FaceAnalyzer(Protocol):
    def detect(self, bgr: np.ndarray) -> list[DetectedFace]: ...


def normalize(v: np.ndarray) -> np.ndarray:
    v = np.asarray(v, dtype=np.float32)
    n = float(np.linalg.norm(v))
    return v / n if n else v


class InsightFaceAnalyzer:
    def __init__(self, model: str, root: str | None = None, det_size: int = 640):
        from insightface.app import FaceAnalysis

        kwargs = {"root": root} if root else {}
        self._app = FaceAnalysis(
            name=model,
            allowed_modules=["detection", "recognition", "landmark_3d_68"],
            providers=["CPUExecutionProvider"],
            **kwargs,
        )
        self._app.prepare(ctx_id=-1, det_size=(det_size, det_size))
        self._lock = threading.Lock()  # onnxruntime sessions are shared; keep calls serial per process

    def detect(self, bgr: np.ndarray) -> list[DetectedFace]:
        with self._lock:
            faces = self._app.get(bgr)
        out = []
        for f in faces:
            x1, y1, x2, y2 = (int(round(c)) for c in f.bbox)
            pose = getattr(f, "pose", None)
            out.append(DetectedFace(
                bbox=(x1, y1, x2, y2),
                det_score=float(f.det_score),
                embedding=normalize(f.embedding),
                yaw=float(pose[1]) if pose is not None else None,
            ))
        return out


_analyzer: FaceAnalyzer | None = None
_lock = threading.Lock()


def get_analyzer() -> FaceAnalyzer:
    global _analyzer
    if _analyzer is None:
        with _lock:
            if _analyzer is None:
                _analyzer = build_analyzer(get_settings().face_model)
    return _analyzer


def build_analyzer(model: str) -> FaceAnalyzer:
    home = get_settings().insightface_home
    if model == "auraface":
        from .auraface import AuraFaceAnalyzer

        return AuraFaceAnalyzer(home)
    return InsightFaceAnalyzer(model, home)


def set_analyzer(a: FaceAnalyzer | None) -> None:
    """Swap the model (tests use a fake one)."""
    global _analyzer
    _analyzer = a
