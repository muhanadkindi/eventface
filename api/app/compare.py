"""Compare face models on your own photos. Nothing is uploaded or stored in the app's database.

    python -m app.compare PHOTOS SELFIES [--truth truth.csv] [--threshold 0.45]

PHOTOS   folder of event photos
SELFIES  folder with one clear photo per person, named after them (sara.jpg)
truth    optional CSV of `person,photo filename`, one line for every photo a person is really in
"""
import argparse
import csv
from pathlib import Path

import numpy as np

from .config import get_settings
from .services import images
from .services.faces import FaceAnalyzer, build_analyzer

EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
THRESHOLDS = (0.30, 0.35, 0.40, 0.45, 0.50, 0.55)


def faces_in(analyzer: FaceAnalyzer, path: Path) -> list:
    bgr, _ = images.to_bgr(images.open_image(path.read_bytes()), max_side=1920)
    s = get_settings()
    return [f for f in analyzer.detect(bgr) if f.det_score >= s.min_det_score and f.width >= s.min_face_px]


def scores(analyzer: FaceAnalyzer, photos: list[Path], selfies: list[Path]) -> dict[str, dict[str, float]]:
    """person -> photo name -> best similarity of any face in that photo."""
    queries = {}
    for p in selfies:
        found = faces_in(analyzer, p)
        if not found:
            print(f"  no face found in selfie {p.name}, skipping it")
            continue
        queries[p.stem] = max(found, key=lambda f: f.width).embedding
    out = {name: {} for name in queries}
    for photo in photos:
        found = faces_in(analyzer, photo)
        for name, q in queries.items():
            out[name][photo.name] = max((float(np.dot(q, f.embedding)) for f in found), default=-1.0)
    return out


def tally(result: dict[str, dict[str, float]], truth: dict[str, set[str]], threshold: float) -> tuple[int, int, int]:
    """(photos found, photos there were to find, wrong photos shown) over everyone listed in truth."""
    found = total = wrong = 0
    for name, real in truth.items():
        if name not in result:
            continue
        shown = {photo for photo, score in result[name].items() if score >= threshold}
        found += len(shown & real)
        total += len(real)
        wrong += len(shown - real)
    return found, total, wrong


def read_truth(path: str) -> dict[str, set[str]]:
    truth: dict[str, set[str]] = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.reader(f):
            if len(row) >= 2:
                truth.setdefault(row[0].strip(), set()).add(row[1].strip())
    return truth


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("photos", type=Path)
    ap.add_argument("selfies", type=Path)
    ap.add_argument("--truth")
    ap.add_argument("--threshold", type=float, default=get_settings().default_threshold)
    ap.add_argument("--models", default="buffalo_l,auraface")
    args = ap.parse_args()

    photos, selfies = (sorted(p for p in d.iterdir() if p.suffix.lower() in EXTENSIONS)
                       for d in (args.photos, args.selfies))
    if not photos or not selfies:
        raise SystemExit("Both folders need at least one JPEG, PNG or WebP picture.")
    truth = read_truth(args.truth) if args.truth else None

    for model in args.models.split(","):
        print(f"\n== {model} ({len(photos)} photos, {len(selfies)} people)")
        result = scores(build_analyzer(model), photos, selfies)
        if truth:
            print("strictness  found  wrong")
            for t in THRESHOLDS:
                found, total, wrong = tally(result, truth, t)
                print(f"{t:>10.2f}  {found}/{total}  {wrong}")
        else:
            for name, by_photo in result.items():
                shown = sorted((p for p, s in by_photo.items() if s >= args.threshold), key=lambda p: -by_photo[p])
                print(f"{name}: {len(shown)} photos: {', '.join(shown)}")


if __name__ == "__main__":
    main()
