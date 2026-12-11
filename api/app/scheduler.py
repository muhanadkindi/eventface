"""Hourly sweep: delete expired events (photos + embeddings + files) and abandoned uploads."""
import logging
import time

from .jobs import expire_events

INTERVAL = 3600

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    log = logging.getLogger("eventface.scheduler")
    while True:
        try:
            log.info("sweep %s", expire_events())
        except Exception:
            log.exception("sweep failed")
        time.sleep(INTERVAL)
