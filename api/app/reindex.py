"""Redo face detection for every photo. Needed after changing FACE_MODEL: two models' numbers can't be compared.

    docker compose exec worker python -m app.reindex
"""
from sqlalchemy import select

from .db import SessionLocal
from .jobs import process_photo
from .models import Photo


def main() -> None:
    with SessionLocal() as db:
        ids = db.scalars(select(Photo.id).where(Photo.status.in_(("done", "failed")))).all()
    for n, photo_id in enumerate(ids, 1):
        process_photo(str(photo_id))
        print(f"{n}/{len(ids)}", flush=True)


if __name__ == "__main__":
    main()
