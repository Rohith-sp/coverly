import asyncio
import time
from pathlib import Path

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from jwt.algorithms import ECAlgorithm
from pydantic import ValidationError

import db
import worker
from config import Settings, get_settings
from pipeline import parse, search, tag, transcripts
from schemas import ModuleOut, Segment, Tag, TopicOut, Transcript, TranscriptLine, Video

_HS_SECRET = "test-secret-key-at-least-32-bytes!"  # noqa: S105


def _hs_token(
    sub: str = "user-a",
    *,
    exp_offset: int = 3600,
    aud: str = "authenticated",
    secret: str = _HS_SECRET,
    extra: dict[str, object] | None = None,
) -> str:
    payload: dict[str, object] = {
        "sub": sub,
        "aud": aud,
        "exp": int(time.time()) + exp_offset,
        "email": f"{sub}@example.com",
        **(extra or {}),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _mock_pipeline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY_1", "k")
    monkeypatch.setenv("YOUTUBE_API_KEY", "yt")
    get_settings.cache_clear()

    async def fake_parse(_c: object, _text: str) -> tuple[str, list[ModuleOut], int]:
        return "My Plan", [ModuleOut(name="Mod", topics=[TopicOut(topic_id="t1", name="T1")])], 5

    async def fake_search(
        _c: object, _k: str, topics: list[object], _l: str, _m: int
    ) -> search.SearchOutcome:
        ids = {str(getattr(t, "topic_id")): ["v1"] for t in topics}  # noqa: B009
        return search.SearchOutcome(ids, 100 * len(topics), False)

    async def fake_videos(_c: object, _k: str, ids: list[str]) -> search.VideosOutcome:
        vids = [
            Video(
                id=vid,
                title=f"Title {vid}",
                channel_id="c1",
                channel_title="Channel",
                duration_s=600,
                views=1000,
                likes=50,
                published_at=None,
                description="",
            )
            for vid in ids
        ]
        return search.VideosOutcome(vids, 1, False)

    async def fake_tr(vid: str, _l: list[str], _s: object = None) -> Transcript:
        return Transcript(
            video_id=vid,
            language="en",
            source="manual",
            lines=[TranscriptLine(start_s=0, duration_s=5, text="t1 basics")],
        )

    async def fake_tag(
        _c: object,
        topics: list[object],
        segs: list[Segment],
        _s: object = None,
        **_kw: object,
    ) -> tag.TagOutcome:
        tags = [
            Tag(
                segment_id=segs[0].id,
                topic_id=str(getattr(t, "topic_id")),  # noqa: B009
                depth=3,
                confidence=0.9,
            )
            for t in topics
        ]
        return tag.TagOutcome(tags, 10, 0)

    monkeypatch.setattr(parse, "parse_plan", fake_parse)
    monkeypatch.setattr(search, "search_topics", fake_search)
    monkeypatch.setattr(search, "fetch_videos", fake_videos)
    monkeypatch.setattr(transcripts, "fetch_transcript", fake_tr)
    monkeypatch.setattr(tag, "tag_segments", fake_tag)


def test_config_supabase_settings() -> None:
    cfg = Settings(supabase_url="https://proj.supabase.co///")
    assert cfg.supabase_url == "https://proj.supabase.co"
    assert cfg.auth_enabled is True

    http_cfg = Settings(supabase_url="http://localhost:54321/")
    assert http_cfg.supabase_url == "http://localhost:54321"
    assert http_cfg.auth_enabled is True

    secret_cfg = Settings(supabase_jwt_secret="secret")  # noqa: S106
    assert secret_cfg.auth_enabled is True

    disabled_cfg = Settings(supabase_url="   ", supabase_jwt_secret="   ")  # noqa: S106
    assert disabled_cfg.auth_enabled is False

    with pytest.raises(ValidationError):
        Settings(supabase_url="ftp://proj.supabase.co")
    with pytest.raises(ValidationError):
        Settings(supabase_url="proj.supabase.co")


def test_hs256_auth_and_error_cases(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, conn: db.Connection
) -> None:
    _mock_pipeline(monkeypatch)
    monkeypatch.setenv("SUPABASE_JWT_SECRET", _HS_SECRET)
    get_settings.cache_clear()

    assert client.get("/plans").status_code == 401
    assert client.get("/plans", headers={"Authorization": "Basic abc"}).status_code == 401
    assert client.get("/plans", headers={"Authorization": "Bearer   "}).status_code == 401
    assert client.get("/plans", headers=_auth_header("not-a-jwt")).status_code == 401
    bad_sig = _hs_token(secret="wrong-" + _HS_SECRET)
    assert client.get("/plans", headers=_auth_header(bad_sig)).status_code == 401
    assert client.get("/plans", headers=_auth_header(_hs_token(exp_offset=-10))).status_code == 401
    assert client.get("/plans", headers=_auth_header(_hs_token(aud="anon"))).status_code == 401

    no_sub = jwt.encode(
        {"aud": "authenticated", "exp": int(time.time()) + 300},
        _HS_SECRET,
        algorithm="HS256",
    )
    assert client.get("/plans", headers=_auth_header(no_sub)).status_code == 401

    # Unsupported / unconfigured alg
    ec_key = ec.generate_private_key(ec.SECP256R1())
    es_tok = jwt.encode(
        {"sub": "user-a", "aud": "authenticated", "exp": int(time.time()) + 300},
        ec_key,
        algorithm="ES256",
        headers={"kid": "k1"},
    )
    assert client.get("/plans", headers=_auth_header(es_tok)).status_code == 401

    # Valid HS256 token succeeds and persists user_id
    r_create = client.post(
        "/plans",
        json={"text": "Topic 1", "level": "beginner", "language": "en"},
        headers=_auth_header(_hs_token("user-a")),
    )
    assert r_create.status_code == 200
    plan_id = r_create.json()["plan_id"]
    row = conn.execute("SELECT user_id FROM plans WHERE id=?", (plan_id,)).fetchone()
    assert row is not None and row["user_id"] == "user-a"


def test_es256_jwks_verification_cache_and_kid_refresh(
    db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from main import app

    monkeypatch.setenv("SUPABASE_URL", "https://proj.supabase.co/")
    get_settings.cache_clear()

    key1 = ec.generate_private_key(ec.SECP256R1())
    key2 = ec.generate_private_key(ec.SECP256R1())
    jwk1 = ECAlgorithm.to_jwk(key1.public_key(), as_dict=True)
    jwk1["kid"] = "k1"
    jwk1["alg"] = "ES256"
    jwk2 = ECAlgorithm.to_jwk(key2.public_key(), as_dict=True)
    jwk2["kid"] = "k2"
    jwk2["alg"] = "ES256"

    active_keys: list[dict[str, object]] = [jwk1]
    jwks_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal jwks_calls
        assert str(request.url) == "https://proj.supabase.co/auth/v1/.well-known/jwks.json"
        jwks_calls += 1
        return httpx.Response(200, json={"keys": active_keys})

    tok1 = jwt.encode(
        {"sub": "es-user", "aud": "authenticated", "exp": int(time.time()) + 300},
        key1,
        algorithm="ES256",
        headers={"kid": "k1"},
    )
    tok2 = jwt.encode(
        {"sub": "es-user", "aud": "authenticated", "exp": int(time.time()) + 300},
        key2,
        algorithm="ES256",
        headers={"kid": "k2"},
    )
    tok_unknown = jwt.encode(
        {"sub": "es-user", "aud": "authenticated", "exp": int(time.time()) + 300},
        key2,
        algorithm="ES256",
        headers={"kid": "missing"},
    )

    with TestClient(app) as client:
        mock_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        app.state.http = mock_http

        # First call fetches JWKS once
        assert client.get("/plans", headers=_auth_header(tok1)).status_code == 200
        assert jwks_calls == 1

        # Second call uses cached JWKS
        assert client.get("/plans", headers=_auth_header(tok1)).status_code == 200
        assert jwks_calls == 1

        # Key rotation: unknown kid triggers one refresh and succeeds
        active_keys = [jwk1, jwk2]
        assert client.get("/plans", headers=_auth_header(tok2)).status_code == 200
        assert jwks_calls == 2

        # Still-unknown kid refreshes once and returns 401
        assert client.get("/plans", headers=_auth_header(tok_unknown)).status_code == 401
        assert jwks_calls == 3

        # HS256 rejected when SUPABASE_JWT_SECRET is unset
        assert client.get("/plans", headers=_auth_header(_hs_token("es-user"))).status_code == 401


def test_email_verification_enforced_and_configurable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SUPABASE_JWT_SECRET", _HS_SECRET)
    get_settings.cache_clear()

    unverified_meta = _hs_token("u1", extra={"user_metadata": {"email_verified": False}})
    r1 = client.get("/plans", headers=_auth_header(unverified_meta))
    assert r1.status_code == 403
    assert "Email not verified" in r1.json()["detail"]

    unconfirmed_meta = _hs_token("u1", extra={"user_metadata": {"email_confirmed_at": None}})
    assert client.get("/plans", headers=_auth_header(unconfirmed_meta)).status_code == 403

    unconfirmed_top = _hs_token("u1", extra={"email_confirmed_at": ""})
    assert client.get("/plans", headers=_auth_header(unconfirmed_top)).status_code == 403

    monkeypatch.setenv("REQUIRE_VERIFIED_EMAIL", "false")
    get_settings.cache_clear()
    assert client.get("/plans", headers=_auth_header(unverified_meta)).status_code == 200


def test_cross_user_isolation_and_list_plans(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, conn: db.Connection
) -> None:
    _mock_pipeline(monkeypatch)
    monkeypatch.setenv("SUPABASE_JWT_SECRET", _HS_SECRET)
    get_settings.cache_clear()

    headers_a = _auth_header(_hs_token("user-a"))
    headers_b = _auth_header(_hs_token("user-b"))

    res_a = client.post(
        "/plans",
        json={"text": "Plan A", "level": "interview", "language": "en", "budget_hours": 1.5},
        headers=headers_a,
    )
    assert res_a.status_code == 200
    plan_a = res_a.json()["plan_id"]

    res_b = client.post(
        "/plans",
        json={"text": "Plan B", "level": "beginner", "language": "hi"},
        headers=headers_b,
    )
    assert res_b.status_code == 200
    plan_b = res_b.json()["plan_id"]

    # GET /plans returns only the signed-in user's plans
    list_a = client.get("/plans", headers=headers_a)
    assert list_a.status_code == 200
    assert [p["plan_id"] for p in list_a.json()] == [plan_a]
    assert list_a.json()[0]["budget_hours"] == 1.5
    assert list_a.json()[0]["has_result"] is False
    assert list_a.json()[0]["created_at"]

    list_b = client.get("/plans", headers=headers_b)
    assert list_b.status_code == 200
    assert [p["plan_id"] for p in list_b.json()] == [plan_b]
    assert list_b.json()[0]["budget_hours"] is None

    # User A runs plan_a
    run_a = client.post(f"/plans/{plan_a}/run", headers=headers_a)
    assert run_a.status_code == 200
    job_a = run_a.json()["job_id"]
    assert asyncio.run(worker.run_pending()) == 1

    # User B cannot access or mutate User A's plan, result, or job
    assert client.get(f"/plans/{plan_a}", headers=headers_b).status_code == 403
    assert (
        client.put(
            f"/plans/{plan_a}/topics",
            json={"modules": [{"name": "M", "topics": [{"name": "New"}]}]},
            headers=headers_b,
        ).status_code
        == 403
    )
    assert client.post(f"/plans/{plan_a}/run", headers=headers_b).status_code == 403
    assert client.get(f"/plans/{plan_a}/result", headers=headers_b).status_code == 403
    assert client.get(f"/jobs/{job_a}", headers=headers_b).status_code == 403

    # User A can access own plan, job, and result
    assert client.get(f"/plans/{plan_a}", headers=headers_a).status_code == 200
    assert client.get(f"/jobs/{job_a}", headers=headers_a).status_code == 200
    assert client.get(f"/plans/{plan_a}/result", headers=headers_a).status_code == 200
    list_a_after = client.get("/plans", headers=headers_a).json()
    assert list_a_after[0]["has_result"] is True

    # Verify update_topics succeeds for owner when no active job
    conn.execute("UPDATE jobs SET status='done' WHERE id=?", (job_a,))
    conn.commit()
    assert (
        client.put(
            f"/plans/{plan_a}/topics",
            json={"modules": [{"name": "M", "topics": [{"topic_id": "t1", "name": "T1"}]}]},
            headers=headers_a,
        ).status_code
        == 200
    )

    # Verify result row check still returns 403 for User B even when result absent
    assert client.get(f"/plans/{plan_a}/result", headers=headers_b).status_code == 403


def test_cors_preflight_allows_authorization_header(client: TestClient) -> None:
    r = client.options(
        "/plans",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "Authorization, Content-Type",
        },
    )
    assert r.status_code == 200
    allowed = r.headers.get("access-control-allow-headers", "").lower()
    assert "authorization" in allowed
    assert "content-type" in allowed
