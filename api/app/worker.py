"""RQ worker. Loads the face model once, then runs jobs in-process (no fork per job).

Run more copies (`docker compose up --scale worker=3`) to process faster.
"""
import logging

from rq import SimpleWorker

from .services import storage
from .services.faces import get_analyzer
from .services.jobqueue import queue, redis

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    get_analyzer()  # downloads buffalo_l on first run (~280 MB), then loads it
    storage.ensure_bucket()
    SimpleWorker([queue()], connection=redis()).work(with_scheduler=False)
