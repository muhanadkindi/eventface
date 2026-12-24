from app.config import Settings, get_settings

from .conftest import create_event, signup


def test_hosted_database_urls_get_the_driver():
    for url in ("postgres://u:p@h/db", "postgresql://u:p@h/db", "postgresql+psycopg://u:p@h/db"):
        assert Settings(database_url=url).database_url == "postgresql+psycopg://u:p@h/db"


def test_signup_can_be_closed(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "allow_signup", False)
    r = client.post("/api/auth/signup", json={"email": "x@example.com", "password": "long enough"})
    assert r.status_code == 403 and r.json()["code"] == "signup_closed"


def test_forged_ip_headers_do_not_dodge_pin_limit(client, monkeypatch):
    signup(client)
    token = create_event(client, pin="4321")["guest_url"].rsplit("/", 1)[1]
    monkeypatch.setattr(get_settings(), "proxy_secret", "s3cret")

    def guess(headers):
        return client.post(f"/api/g/{token}/session", json={"consent": True, "pin": "0000"}, headers=headers)

    codes = [guess({"X-Forwarded-For": f"9.9.9.{i}", "X-EF-Client-IP": f"8.8.8.{i}"}).status_code for i in range(6)]
    assert codes == [403] * 5 + [429]
    # the real web proxy knows the secret, so its visitors are counted separately
    assert guess({"X-EF-Proxy-Secret": "s3cret", "X-EF-Client-IP": "7.7.7.7"}).status_code == 403


def test_every_table_has_row_level_security(client):
    from sqlalchemy import text

    from app.db import engine

    with engine.connect() as c:
        open_tables = c.execute(text(
            "SELECT relname FROM pg_class WHERE relkind = 'r' AND relnamespace = 'public'::regnamespace "
            "AND NOT relrowsecurity")).scalars().all()
    assert open_tables == []
