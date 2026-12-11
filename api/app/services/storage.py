"""S3-compatible storage (MinIO locally). Every photo is reached through signed, expiring URLs."""
from collections.abc import Iterator
from functools import lru_cache

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

from ..config import get_settings


def _client(endpoint: str | None):
    s = get_settings()
    return boto3.client(
        "s3",
        endpoint_url=endpoint or None,
        aws_access_key_id=s.s3_access_key,
        aws_secret_access_key=s.s3_secret_key,
        region_name=s.s3_region,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


@lru_cache
def client():
    return _client(get_settings().s3_endpoint)


@lru_cache
def public_client():
    """Signs URLs for the host the browser reaches (differs from the in-network host in Docker)."""
    s = get_settings()
    return _client(s.s3_public_endpoint or s.s3_endpoint)


def reset_clients() -> None:
    client.cache_clear()
    public_client.cache_clear()


def bucket() -> str:
    return get_settings().s3_bucket


def ensure_bucket() -> None:
    c = client()
    try:
        c.head_bucket(Bucket=bucket())
    except ClientError:
        c.create_bucket(Bucket=bucket())


def put_bytes(key: str, data: bytes, content_type: str = "image/jpeg") -> None:
    client().put_object(Bucket=bucket(), Key=key, Body=data, ContentType=content_type)


def get_bytes(key: str) -> bytes:
    return client().get_object(Bucket=bucket(), Key=key)["Body"].read()


def stream(key: str, chunk: int = 1 << 16) -> Iterator[bytes]:
    body = client().get_object(Bucket=bucket(), Key=key)["Body"]
    yield from body.iter_chunks(chunk)


def head(key: str) -> dict | None:
    try:
        return client().head_object(Bucket=bucket(), Key=key)
    except ClientError:
        return None


def presign_put(key: str, content_type: str, ttl: int | None = None) -> str:
    return public_client().generate_presigned_url(
        "put_object",
        Params={"Bucket": bucket(), "Key": key, "ContentType": content_type},
        ExpiresIn=ttl or get_settings().url_ttl_seconds * 6,
    )


def presign_get(key: str, download_name: str | None = None, ttl: int | None = None) -> str:
    params = {"Bucket": bucket(), "Key": key}
    if download_name:
        safe = download_name.replace('"', "").replace("\\", "")
        params["ResponseContentDisposition"] = f'attachment; filename="{safe}"'
    return public_client().generate_presigned_url(
        "get_object", Params=params, ExpiresIn=ttl or get_settings().url_ttl_seconds
    )


def delete_keys(keys: list[str]) -> None:
    keys = [k for k in keys if k]
    for i in range(0, len(keys), 1000):
        client().delete_objects(
            Bucket=bucket(), Delete={"Objects": [{"Key": k} for k in keys[i:i + 1000]], "Quiet": True}
        )


def delete_prefix(prefix: str) -> int:
    n = 0
    paginator = client().get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket(), Prefix=prefix):
        keys = [o["Key"] for o in page.get("Contents", [])]
        delete_keys(keys)
        n += len(keys)
    return n


def event_prefix(event_id) -> str:
    return f"events/{event_id}/"


def photo_keys(event_id, photo_id) -> dict[str, str]:
    base = event_prefix(event_id)
    return {
        "original": f"{base}original/{photo_id}",
        "web": f"{base}web/{photo_id}.jpg",
        "thumb": f"{base}thumb/{photo_id}.jpg",
    }
