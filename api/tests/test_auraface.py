import numpy as np

from app.compare import tally
from app.services import auraface, faces


def kps(nose_x, roll=0.0):
    pts = np.array([[-30, 0], [30, 0], [nose_x, 25], [-22, 50], [22, 50]], dtype=np.float32)
    c, s = np.cos(roll), np.sin(roll)
    return pts @ np.array([[c, s], [-s, c]], dtype=np.float32)


def test_yaw_follows_the_nose_and_ignores_head_tilt():
    assert abs(auraface.estimate_yaw(kps(0))) < 0.5
    assert auraface.estimate_yaw(kps(10)) > 12 and auraface.estimate_yaw(kps(-10)) < -12
    assert abs(auraface.estimate_yaw(kps(0, roll=0.4))) < 15  # tilting alone stays below a turn
    assert abs(auraface.estimate_yaw(kps(10, roll=0.4)) - auraface.estimate_yaw(kps(10))) < 12


def test_same_face_found_at_two_scales_is_kept_once():
    def row(x, score):
        return np.array([x, 10, 100, 100] + [0] * 10 + [score], dtype=np.float32)

    kept = auraface.merge_detections([row(10, 0.8), row(14, 0.9), row(400, 0.7)])
    assert sorted(round(float(f[14]), 1) for f in kept) == [0.7, 0.9]
    assert auraface.merge_detections([]) == []


def test_face_model_setting_picks_the_analyzer(monkeypatch):
    monkeypatch.setattr(auraface, "AuraFaceAnalyzer", lambda home: "aura")
    monkeypatch.setattr(faces, "InsightFaceAnalyzer", lambda model, home: model)
    assert faces.build_analyzer("auraface") == "aura"
    assert faces.build_analyzer("buffalo_l") == "buffalo_l"


def test_compare_counts_found_missed_and_wrong():
    result = {"sara": {"a.jpg": 0.7, "b.jpg": 0.3, "c.jpg": 0.5}}
    truth = {"sara": {"a.jpg", "b.jpg"}, "nobody": {"a.jpg"}}
    assert tally(result, truth, 0.45) == (1, 2, 1)
