"""Redis connection, RQ queue and fixed-window rate limiting."""
from fastapi import HTTPException
from redis import Redis
from rq import Queue

from ..config import get_settings

_redis: Redis | None = None
_queue: Queue | None = None


def redis() -> Redis:
    global _redis
    if _redis is None:
        _redis = Redis.from_url(get_settings().redis_url)
    return _redis


def queue() -> Queue:
    global _queue
    if _queue is None:
        _queue = Queue("photos", connection=redis(), default_timeout=600)
    return _queue


def configure(r: Redis, q: Queue) -> None:
    """Tests inject fakeredis and a synchronous queue."""
    global _redis, _queue
    _redis, _queue = r, q


def rate_limit(name: str, key: str, limit: tuple[int, int]) -> None:
    count, window = limit
    rkey = f"rl:{name}:{key}"
    pipe = redis().pipeline()
    pipe.incr(rkey)
    pipe.expire(rkey, window, nx=True)
    n, _ = pipe.execute()
    if n > count:
        ttl = redis().ttl(rkey)
        raise HTTPException(
            429,
            detail={"code": "rate_limited", "message": "Too many tries. Please wait a few minutes and try again."},
            headers={"Retry-After": str(max(ttl, 1))},
        )

