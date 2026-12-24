"""AuraFace (Apache-2.0 embeddings) with the YuNet detector (MIT): a stack that may be sold.

The AuraFace download on Hugging Face also ships InsightFace's SCRFD detector and landmark models, which
are non-commercial. Only glintr100.onnx is fetched and used here. InsightFace's MIT-licensed *code* does
the alignment and runs the embedding model; none of its pretrained weights are involved.
"""
from __future__ import annotations

import logging
import math
import os
import shutil
import tempfile
import threading
import urllib.request
from types import SimpleNamespace

import cv2
import numpy as np

from .faces import DetectedFace, normalize

log = logging.getLogger(__name__)

FILES = {
    "glintr100.onnx": "https://huggingface.co/fal/AuraFace-v1/resolve/main/glintr100.onnx",
    "yunet.onnx": "https://huggingface.co/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx",
}

# YuNet finds faces from roughly 10 to 300 px, so large close-ups (selfies) need a smaller copy too.
DETECT_SIDES = (1920, 640)
NOSE_DEPTH = 0.55  # nose tip in front of the eyes, as a share of the distance between them


def model_files(home: str | None) -> dict[str, str]:
    """Paths of the two model files, downloading any that are missing."""
    folder = os.path.join(os.path.expanduser(home or "~/.insightface"), "models", "auraface")
    os.makedirs(folder, exist_ok=True)
    out = {}
    for name, url in FILES.items():
        path = os.path.join(folder, name)
        if not os.path.exists(path):
            log.info("downloading %s", url)
            # a random name: the api and worker containers share this folder and can both be downloading
            fd, part = tempfile.mkstemp(dir=folder, suffix=".part")
            with urllib.request.urlopen(url, timeout=120) as r, os.fdopen(fd, "wb") as f:
                shutil.copyfileobj(r, f)
            os.replace(part, path)  # never leave a half-written model behind
        out[name] = path
    return out


def estimate_yaw(kps: np.ndarray) -> float:
    """Head turn in degrees from five landmarks: how far the nose sits off the middle of the eyes.

    Rough, but the liveness check only needs the change between frames.
    """
    left, right, nose = kps[0], kps[1], kps[2]
    axis = right - left
    span = float(np.linalg.norm(axis))
    if span == 0:
        return 0.0
    offset = float(np.dot(nose - (left + right) / 2, axis / span)) / span
    return math.degrees(math.atan(offset / NOSE_DEPTH))


def merge_detections(found: list[np.ndarray], iou: float = 0.3) -> list[np.ndarray]:
    """Drop duplicates of the same face found at two scales. Rows are YuNet's [x, y, w, h, 10 kps, score]."""
    if not found:
        return []
    boxes = [[float(v) for v in f[:4]] for f in found]
    scores = [float(f[14]) for f in found]
    keep = cv2.dnn.NMSBoxes(boxes, scores, 0.0, iou)
    return [found[int(i)] for i in np.asarray(keep).reshape(-1)]


class AuraFaceAnalyzer:
    def __init__(self, home: str | None = None, score_threshold: float = 0.6):
        from insightface.model_zoo.arcface_onnx import ArcFaceONNX
        from onnxruntime import InferenceSession

        files = model_files(home)
        self._detector = cv2.FaceDetectorYN.create(files["yunet.onnx"], "", (320, 320), score_threshold, 0.3, 5000)
        session = InferenceSession(files["glintr100.onnx"], providers=["CPUExecutionProvider"])
        self._recognizer = ArcFaceONNX(model_file=files["glintr100.onnx"], session=session)
        self._lock = threading.Lock()

    def _find(self, bgr: np.ndarray) -> list[np.ndarray]:
        h, w = bgr.shape[:2]
        found, done = [], set()
        for side in DETECT_SIDES:
            scale = min(1.0, side / max(h, w))
            if scale in done:
                continue
            done.add(scale)
            small = bgr if scale == 1.0 else cv2.resize(bgr, (round(w * scale), round(h * scale)))
            self._detector.setInputSize((small.shape[1], small.shape[0]))
            _, faces = self._detector.detect(small)
            for f in [] if faces is None else faces:
                f = f.copy()
                f[:14] /= scale
                found.append(f)
        return merge_detections(found)

    def detect(self, bgr: np.ndarray) -> list[DetectedFace]:
        out = []
        with self._lock:
            for f in self._find(bgr):
                x, y, w, h = (float(v) for v in f[:4])
                # YuNet's point order (image-left eye first) is the order the alignment expects
                kps = np.asarray(f[4:14], dtype=np.float32).reshape(5, 2)
                face = SimpleNamespace(kps=kps)
                embedding = self._embed(bgr, face)
                out.append(DetectedFace(
                    bbox=(round(x), round(y), round(x + w), round(y + h)),
                    det_score=float(f[14]),
                    embedding=normalize(embedding),
                    yaw=estimate_yaw(kps),
                ))
        return out

    def _embed(self, bgr: np.ndarray, face: SimpleNamespace) -> np.ndarray:
        from insightface.utils import face_align

        aligned = face_align.norm_crop(bgr, landmark=face.kps, image_size=self._recognizer.input_size[0])
        return self._recognizer.get_feat(aligned).flatten()
