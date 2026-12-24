from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://eventface:eventface@localhost:5432/eventface"
    redis_url: str = "redis://localhost:6379/0"

    s3_endpoint: str = "http://localhost:9000"
    # host the browser reaches; presigned URLs are signed for this host
    s3_public_endpoint: str = "http://localhost:9000"
    s3_access_key: str = "eventface"
    s3_secret_key: str = "eventface-secret"
    s3_bucket: str = "eventface"
    s3_region: str = "us-east-1"

    secret_key: str = "dev-only-change-me"
    public_web_url: str = "http://localhost:3000"
    cookie_secure: bool = False
    # trust X-Forwarded-For (the Next.js proxy sets it); turn off if the API is exposed directly
    trust_proxy: bool = True
    # Set the same value on the web app and the API when the API has a public address: the API then
    # believes the visitor's IP only from requests that carry it (rate limits can't be dodged).
    proxy_secret: str = ""
    allow_signup: bool = True      # set false once your own account exists on a public server
    max_upload_mb: int = 60
    upload_batch: int = 100

    face_model: str = "buffalo_l"
    insightface_home: str | None = None
    min_det_score: float = 0.6
    min_face_px: int = 40          # event photos: ignore faces smaller than this
    selfie_min_face_frac: float = 0.08  # selfie: faces narrower than 8% of the frame are background

    default_threshold: float = 0.45
    default_expiry_days: int = 90
    url_ttl_seconds: int = 600
    download_ttl_seconds: int = 900
    guest_session_seconds: int = 7200

    # rate limits: (count, window seconds)
    rl_search_ip: tuple[int, int] = (10, 600)
    rl_search_event: tuple[int, int] = (300, 3600)
    rl_pin_ip: tuple[int, int] = (5, 900)

    liveness_min_yaw_delta: float = 12.0
    liveness_same_person: float = 0.6

    @field_validator("database_url")
    @classmethod
    def _psycopg_driver(cls, v: str) -> str:
        """Hosts hand out postgres:// or postgresql:// URLs; SQLAlchemy needs the driver named."""
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix):]
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()
