import time
from collections.abc import Iterator

import jwt
import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

import identity
from config import Settings, get_settings

_SECRET = "s" * 40


def _req(peer: str, xff: str | None) -> Request:
    headers = [(b"x-forwarded-for", xff.encode())] if xff else []
    return Request({"type": "http", "headers": headers, "client": (peer, 1234), "state": {}})


@pytest.fixture
def trusted(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("TRUSTED_PROXIES", "10.0.0.0/8, 127.0.0.1")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_xff_ignored_without_trusted_proxy() -> None:
    assert identity.client_key(_req("203.0.113.9", "1.2.3.4")) == "ip:203.0.113.9"


def test_xff_ignored_when_peer_untrusted(trusted: None) -> None:
    assert identity.client_key(_req("203.0.113.9", "1.2.3.4")) == "ip:203.0.113.9"


def test_xff_rightmost_untrusted_hop(trusted: None) -> None:
    # attacker prepends 9.9.9.9; real client 198.51.100.7 seen by the proxy chain
    assert identity.client_key(_req("10.0.0.5", "9.9.9.9, 198.51.100.7, 10.0.0.2")) == (
        "ip:198.51.100.7"
    )


def test_xff_malformed_falls_back_to_peer(trusted: None) -> None:
    assert identity.client_key(_req("10.0.0.5", "garbage")) == "ip:10.0.0.5"


def test_client_key_prefers_user_id(trusted: None) -> None:
    r = _req("10.0.0.5", "198.51.100.7")
    r.state.user_id = "u1"
    assert identity.client_key(r) == "user:u1"


def test_invalid_trusted_proxy_rejected() -> None:
    with pytest.raises(ValueError):
        _mk(trusted_proxies="not-a-cidr")


def test_require_auth_without_supabase_fails_startup() -> None:
    assert _mk(require_auth=True).startup_problems()
    assert not _mk(require_auth=True, supabase_jwt_secret=_SECRET).startup_problems()
    assert not _mk().startup_problems()


def _mk(**kw: object) -> Settings:
    return Settings.model_validate(kw)


def test_production_requires_hosts_cors_and_auth() -> None:
    base: dict[str, object] = {"env": "production", "supabase_jwt_secret": _SECRET}
    assert len(_mk(**base).startup_problems()) == 2  # default hosts '*' and localhost CORS
    good: dict[str, object] = {
        **base,
        "allowed_hosts": "api.example.com",
        "cors_origin": "https://example.com",
    }
    ok = _mk(**good)
    assert ok.startup_problems() == []
    assert not ok.docs_enabled
    assert any("CORS" in p for p in _mk(**{**good, "cors_origin": "*"}).startup_problems())
    no_auth = _mk(env="production", allowed_hosts="a.com", cors_origin="https://a.com")
    assert any("REQUIRE_AUTH" in p for p in no_auth.startup_problems())


def test_require_auth_never_anonymous(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REQUIRE_AUTH", "true")
    get_settings.cache_clear()
    assert client.get("/plans").status_code == 401


def test_authenticated_users_get_separate_rate_buckets(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SUPABASE_JWT_SECRET", _SECRET)
    monkeypatch.setenv("RATE_LIMIT_WRITE_RPM", "1")
    get_settings.cache_clear()

    def hdr(sub: str) -> dict[str, str]:
        tok = jwt.encode(
            {
                "sub": sub,
                "aud": "authenticated",
                "exp": int(time.time()) + 300,
                "email": f"{sub}@x.com",
            },
            _SECRET,
            algorithm="HS256",
        )
        return {"Authorization": f"Bearer {tok}"}

    codes_a = [client.post("/plans", json={}, headers=hdr("a")).status_code for _ in range(2)]
    assert codes_a[1] == 429
    assert client.post("/plans", json={}, headers=hdr("b")).status_code != 429


def test_plans_owner_key_uses_proxy_aware_identity(trusted: None) -> None:
    from routes import plans

    r = _req("10.0.0.5", "9.9.9.9, 198.51.100.7, 10.0.0.2")
    assert plans._owner_key(r, None) == identity.client_key(r) == "ip:198.51.100.7"
