"""Image decoding, orientation, resizing."""
import io
from datetime import datetime, timezone

import numpy as np
from PIL import ExifTags, Image, ImageOps

Image.MAX_IMAGE_PIXELS = 120_000_000  # refuse decompression bombs

WEB_SIZE = 1600
THUMB_SIZE = 400
DETECT_SIZE = 1920


class BadImage(ValueError):
    pass


def open_image(data: bytes) -> Image.Image:
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception as e:  # PIL raises many types
        raise BadImage(f"not a readable image: {e.__class__.__name__}") from e
    img = ImageOps.exif_transpose(img)
    return img.convert("RGB")


def taken_at(data: bytes) -> datetime | None:
    try:
        exif = Image.open(io.BytesIO(data)).getexif()
        raw = exif.get_ifd(ExifTags.IFD.Exif).get(ExifTags.Base.DateTimeOriginal) or exif.get(ExifTags.Base.DateTime)
        if raw:
            return datetime.strptime(str(raw).strip(), "%Y:%m:%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except Exception:
        pass
    return None


def resized_jpeg(img: Image.Image, max_side: int, quality: int = 82) -> bytes:
    im = img.copy()
    im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality, optimize=True, progressive=True)
    return buf.getvalue()


def to_bgr(img: Image.Image, max_side: int = DETECT_SIZE) -> tuple[np.ndarray, float]:
    """BGR array for the face model, downscaled; returns (array, scale back to original)."""
    w, h = img.size
    scale = min(1.0, max_side / max(w, h))
    im = img if scale == 1.0 else img.resize((round(w * scale), round(h * scale)), Image.Resampling.BILINEAR)
    arr = np.asarray(im)[:, :, ::-1].copy()
    return arr, 1.0 / scale
