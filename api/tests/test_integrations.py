"""Google Calendar sync + Web Push reminders. All Google and push network calls are mocked."""

import asyncio
import base64
import hashlib
import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, time, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

import db
import gcal
import push
import study
import sync
from config import get_settings
from schemas import ProgressUpdate, SchedulePace
from tests.test_study import ITEMS, _seed

TODAY = datetime.now(UTC).date()
NOW = datetime.combine(TODAY, time(12), tzinfo=UTC)
PACE = SchedulePace(mode="hours", hours_per_week=10, study_days=list(range(7)), session_minutes=60)


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


@pytest.fixture
def google_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "cid")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "csecret")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "http://localhost:8000/integrations/google/callback")
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("BACKGROUND_LOOP", "false")
    get_settings.cache_clear()
    gcal.reset_token_cache()
    yield
    gcal.reset_token_cache()
    get_settings.cache_clear()


@pytest.fixture
def push_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    key = ec.generate_private_key(ec.SECP256R1())
    monkeypatch.setenv("VAPID_PRIVATE_KEY", _b64(key.private_numbers().private_value.to_bytes(32)))
    monkeypatch.setenv("VAPID_PUBLIC_KEY", "BPublicKeyForTests")
    monkeypatch.setenv("VAPID_SUBJECT", "mailto:test@example.com")
    monkeypatch.setenv("BACKGROUND_LOOP", "false")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class FakeGoogle:
    """In-memory Google OAuth + Calendar API behind `httpx.MockTransport`."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.events: dict[str, dict[str, object]] = {}
        self.busy: list[dict[str, str]] = []
        self.freebusy_status = 200
        self.patch_missing: set[str] = set()
        self.challenge = ""
        self.revoked: list[str] = []
        self._n = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        self.calls.append((method, path))
        if path == "/token":
            form = parse_qs(request.content.decode())
            if form["grant_type"] == ["authorization_code"]:
                digest = hashlib.sha256(form["code_verifier"][0].encode()).digest()
                assert _b64(digest) == self.challenge
                return httpx.Response(
                    200,
                    json={
                        "access_token": "at-1",
                        "refresh_token": "rt-secret",
                        "expires_in": 3600,
                        "scope": " ".join(gcal.SCOPES),
                    },
                )
            assert form["refresh_token"] == ["rt-secret"]
            return httpx.Response(200, json={"access_token": "at-2", "expires_in": 3600})
        if path == "/revoke":
            self.revoked.append(parse_qs(request.content.decode())["token"][0])
            return httpx.Response(200)
        if path.endswith("/freeBusy"):
            if self.freebusy_status != 200:
                return httpx.Response(self.freebusy_status)
            return httpx.Response(200, json={"calendars": {"primary": {"busy": self.busy}}})
        if path.endswith("/calendars") and method == "POST":
            return httpx.Response(200, json={"id": "cov@group.calendar.google.com"})
        if "/events" in path:
            if method == "POST":
                self._n += 1
                eid = f"ev{self._n}"
                self.events[eid] = json.loads(request.content)
                return httpx.Response(200, json={"id": eid})
            eid = path.rsplit("/", 1)[1]
            if method == "PATCH":
                if eid in self.patch_missing or eid not in self.events:
                    return httpx.Response(404)
                self.events[eid] = json.loads(request.content)
                return httpx.Response(200, json={"id": eid})
            if method == "DELETE":
                self.events.pop(eid, None)
                return httpx.Response(204)
        if "/calendars/" in path:
            return httpx.Response(200 if method == "GET" else 204, json={})
        return httpx.Response(404)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler))

    def count(self, method: str, part: str) -> int:
        return sum(1 for m, p in self.calls if m == method and part in p)

    def count_end(self, method: str, suffix: str) -> int:
        return sum(1 for m, p in self.calls if m == method and p.endswith(suffix))


def _run(fake: FakeGoogle, coro: Callable[[httpx.AsyncClient], object]) -> None:
    async def go() -> None:
        async with fake.client() as http:
            await coro(http)  # type: ignore[misc]

    asyncio.run(go())


def _paced_plan(conn: db.Connection) -> str:
    pid = _seed(conn, ITEMS)
    study.save_pace(conn, "", pid, PACE, TODAY)
    return pid


def _connect(client: TestClient, fake: FakeGoogle) -> None:
    client.app.state.http = fake.client()  # type: ignore[attr-defined]
    r = client.post("/integrations/google/connect")
    assert r.status_code == 200, r.text
    q = parse_qs(urlparse(r.json()["url"]).query)
    assert q["scope"] == [" ".join(gcal.SCOPES)] and q["code_challenge_method"] == ["S256"]
    assert q["redirect_uri"] == ["http://localhost:8000/integrations/google/callback"]
    fake.challenge = q["code_challenge"][0]
    state = q["state"][0]
    cb = client.get(f"/integrations/google/callback?state={state}&code=abc", follow_redirects=False)
    assert cb.status_code == 303
    assert cb.headers["location"].endswith("/settings?google=connected")
    replay = client.get(
        f"/integrations/google/callback?state={state}&code=abc", follow_redirects=False
    )
    assert replay.headers["location"].endswith("google=expired")


def _sessions(conn: db.Connection) -> list[db.Row]:
    return conn.execute("SELECT * FROM study_sessions WHERE active=1 ORDER BY start_at").fetchall()


def test_not_configured_degrades(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("GOOGLE_CLIENT_ID", "TOKEN_ENCRYPTION_KEY", "VAPID_PRIVATE_KEY"):
        monkeypatch.setenv(var, "")
    get_settings.cache_clear()
    out = client.get("/me/integrations").json()
    assert out["google"] == {
        "configured": False,
        "connected": False,
        "sync_status": None,
        "sync_error": None,
        "last_sync_at": None,
    }
    assert out["push"]["configured"] is False
    assert out["prefs"]["window_start"] == 18 * 60
    assert client.post("/integrations/google/connect").status_code == 503
    sub = {"endpoint": "https://push.example/x", "keys": {"p256dh": "a", "auth": "b"}}
    assert client.post("/push/subscriptions", json=sub).status_code == 503


def test_oauth_sync_reschedule_and_disconnect(
    google_env: None, client: TestClient, conn: db.Connection
) -> None:
    fake = FakeGoogle()
    pid = _paced_plan(conn)
    _connect(client, fake)
    acct = conn.execute("SELECT refresh_token_enc FROM google_accounts").fetchone()
    assert acct is not None and "rt-secret" not in acct["refresh_token_enc"]
    assert gcal.decrypt(acct["refresh_token_enc"]) == "rt-secret"

    day_ = TODAY.isoformat()
    fake.busy = [{"start": f"{day_}T18:00:00Z", "end": f"{day_}T18:30:00Z"}]
    _run(fake, lambda http: sync.run_sync(http, "", NOW))
    rows = _sessions(conn)
    # 14 + 35 + 35 min today after the busy half hour, 28 min tomorrow (hours mode, x1.4)
    assert len(rows) == 4 and fake.count_end("POST", "/calendars") == 1
    assert study.as_utc(rows[0]["start_at"]) == datetime.combine(TODAY, time(18, 30), UTC)
    assert all(r["google_event_id"] for r in rows)
    first = fake.events[rows[0]["google_event_id"]]
    assert first["summary"] == "Study: Plan — Video vidA"
    assert "https://www.youtube.com/watch?v=vidA&t=0s" in str(first["description"])
    assert "Topics: T1" in str(first["description"])

    before = len(fake.calls)
    _run(fake, lambda http: sync.run_sync(http, "", NOW))
    assert [m for m, _p in fake.calls[before:]] == ["POST", "GET"]  # freebusy + calendar check

    # Done item: its event is deleted, later sessions move earlier (PATCH); a vanished event
    # is recreated.
    gone_id = rows[0]["google_event_id"]
    fake.patch_missing.add(rows[1]["google_event_id"])
    study.save_progress(conn, "", pid, ITEMS[0], ProgressUpdate(status="done"), NOW)
    _run(fake, lambda http: sync.run_sync(http, "", NOW))
    assert gone_id not in fake.events
    after = _sessions(conn)
    assert len(after) == 3 and all(r["google_event_id"] in fake.events for r in after)
    assert after[0]["google_event_id"] != rows[1]["google_event_id"]  # recreated
    status = client.get("/me/integrations").json()["google"]
    assert status["connected"] and status["sync_status"] == "ok"

    r = client.post("/integrations/google/disconnect", json={"delete_events": True})
    assert r.status_code == 200
    assert (
        fake.revoked == ["rt-secret"] and fake.count_end("DELETE", "group.calendar.google.com") == 1
    )
    assert conn.execute("SELECT COUNT(*) AS n FROM google_accounts").fetchone() == {"n": 0}
    assert not client.get("/me/integrations").json()["google"]["connected"]


def test_sync_failure_is_reported_and_sessions_still_built(
    google_env: None, client: TestClient, conn: db.Connection
) -> None:
    fake = FakeGoogle()
    _paced_plan(conn)
    _connect(client, fake)
    fake.freebusy_status = 500
    _run(fake, lambda http: sync.run_sync(http, "", NOW))
    assert len(_sessions(conn)) == 4
    assert fake.count("POST", "/events") == 0
    g = client.get("/me/integrations").json()["google"]
    assert g["sync_status"] == "failed" and g["sync_error"] == "calendar sync failed, retry"
    assert client.post("/integrations/google/sync").status_code == 200
    row = conn.execute("SELECT sync_status FROM google_accounts").fetchone()
    assert row == {"sync_status": "pending"}


def test_due_claim_is_single_use(conn: db.Connection) -> None:
    import sessions

    sessions.mark_due(conn, "u", NOW, timedelta(0))
    assert sessions.claim_due(conn, "u", NOW)
    assert not sessions.claim_due(conn, "u", NOW)


# --------------------------------------------------------------------------- push


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, object]]:
    box: list[dict[str, object]] = []
    status = {"code": 201}

    def fake_send(sub: db.Row, payload: str) -> int:
        box.append({"endpoint": sub["endpoint"], **json.loads(payload)})
        return status["code"]

    monkeypatch.setattr(push, "_send_one", fake_send)
    box.append({"_status": status})
    return box


def _msgs(sent: list[dict[str, object]]) -> list[dict[str, object]]:
    return [m for m in sent if "_status" not in m]


def _push_setup(client: TestClient, conn: db.Connection) -> list[db.Row]:
    _paced_plan(conn)
    sub = {"endpoint": "https://push.example/sub1", "keys": {"p256dh": "pk", "auth": "au"}}
    assert client.post("/push/subscriptions", json=sub).status_code == 200
    asyncio.run(sync.run_sync(httpx.AsyncClient(), "", NOW))
    return _sessions(conn)


def _remind(row: db.Row) -> datetime:
    value = study.as_utc(row["remind_at"])
    assert value is not None
    return value


def test_reminder_sent_once_with_actions_token(
    push_env: None, client: TestClient, conn: db.Connection, sent: list[dict[str, object]]
) -> None:
    rows = _push_setup(client, conn)
    first = rows[0]
    assert _remind(first) == datetime.combine(TODAY, time(17, 45), UTC)
    assert asyncio.run(push.tick(_remind(first) + timedelta(minutes=1))) == 1
    assert asyncio.run(push.tick(_remind(first) + timedelta(minutes=2))) == 0  # no duplicate
    msgs = _msgs(sent)
    assert len(msgs) == 1 and msgs[0]["url"] == first["url"]
    assert msgs[0]["title"] == "Study: Video vidA"
    claims = push.read_action_token(str(msgs[0]["token"]))
    assert claims["sk"] == first["session_key"]


def test_cap_blocks_second_reminder(
    push_env: None, client: TestClient, conn: db.Connection, sent: list[dict[str, object]]
) -> None:
    rows = _push_setup(client, conn)
    prefs = {"timezone": "UTC", "quiet_start": 0, "quiet_end": 0, "max_push_per_day": 1}
    assert client.put("/me/prefs", json=prefs).status_code == 200
    asyncio.run(push.tick(_remind(rows[0]) + timedelta(minutes=1)))
    asyncio.run(push.tick(_remind(rows[1]) + timedelta(minutes=1)))
    assert len(_msgs(sent)) == 1
    log = {r["session_key"]: r["status"] for r in conn.execute("SELECT * FROM push_log")}
    assert log[rows[1]["session_key"]] == "capped"


def test_quiet_hours_suppress(
    push_env: None, client: TestClient, conn: db.Connection, sent: list[dict[str, object]]
) -> None:
    rows = _push_setup(client, conn)
    prefs = {"timezone": "UTC", "quiet_start": 17 * 60, "quiet_end": 18 * 60}
    assert client.put("/me/prefs", json=prefs).status_code == 200
    asyncio.run(push.tick(_remind(rows[0]) + timedelta(minutes=1)))
    assert _msgs(sent) == []
    assert conn.execute("SELECT status FROM push_log").fetchone() == {"status": "quiet"}


def test_push_actions_done_snooze_skip_and_bad_token(
    push_env: None, client: TestClient, conn: db.Connection, sent: list[dict[str, object]]
) -> None:
    rows = _push_setup(client, conn)
    tok = push.make_action_token("", rows[0]["session_key"], rows[0]["plan_id"], "vidA_0_600")
    r = client.post("/push/action", json={"token": tok, "action": "done"})
    assert r.status_code == 200 and r.json() == {"ok": True, "action": "done"}
    prog = study.load_progress(conn, "", rows[0]["plan_id"])
    assert prog["vidA_0_600"].status == "done"

    sk = rows[1]["session_key"]
    tok2 = push.make_action_token("", sk, rows[1]["plan_id"], rows[1]["item_key"])
    assert client.post("/push/action", json={"token": tok2, "action": "snooze"}).status_code == 200
    new = conn.execute("SELECT remind_at FROM study_sessions WHERE session_key=?", (sk,)).fetchone()
    assert new is not None
    assert _remind(new) > datetime.now(UTC) + timedelta(minutes=55)
    tok3 = push.make_action_token("", sk, rows[1]["plan_id"], "vidC_0_1200")
    assert client.post("/push/action", json={"token": tok3, "action": "skip"}).status_code == 200
    assert study.load_progress(conn, "", rows[0]["plan_id"])["vidC_0_1200"].status == "skipped"

    bad = client.post("/push/action", json={"token": tok[:-3] + "abc", "action": "done"})
    assert bad.status_code == 401


def test_push_action_rejects_other_users_plan(
    push_env: None, client: TestClient, conn: db.Connection
) -> None:
    pid = _seed(conn, ITEMS, user_id="owner-b")
    tok = push.make_action_token("user-a", "k", pid, "vidA_0_600")
    r = client.post("/push/action", json={"token": tok, "action": "done"})
    assert r.status_code == 403


def test_gone_subscription_is_pruned(
    push_env: None, client: TestClient, conn: db.Connection, sent: list[dict[str, object]]
) -> None:
    rows = _push_setup(client, conn)
    status = sent[0]["_status"]
    assert isinstance(status, dict)
    status["code"] = 410
    asyncio.run(push.tick(_remind(rows[0]) + timedelta(minutes=1)))
    assert conn.execute("SELECT COUNT(*) AS n FROM push_subscriptions").fetchone() == {"n": 0}
    out = client.get("/me/integrations").json()
    assert out["push"]["subscriptions"] == 0 and len(out["upcoming"]) >= 1


def test_prefs_validation(client: TestClient) -> None:
    assert client.put("/me/prefs", json={"timezone": "Mars/Base"}).status_code == 422
    assert client.put("/me/prefs", json={"window_start": 60, "window_end": 60}).status_code == 422
    ok = client.put("/me/prefs", json={"timezone": "Asia/Kolkata"})
    assert ok.status_code == 200 and ok.json()["max_push_per_day"] == 3
