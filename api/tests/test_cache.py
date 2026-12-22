import json
from collections.abc import Iterator

import httpx
import pytest

import db
import llm
from config import get_settings
from jobs import _load_tag_cache, _store_tag_cache
from pipeline import tag as tag_mod
from pipeline.search import cache_key, normalize_query
from pipeline.tag import tag_segments
from schemas import Segment, Topic


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def llm_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("GROQ_API_KEY_1", "key-a")
    monkeypatch.setenv("LLM_MODEL_SMALL", "model-small")
    monkeypatch.setenv("TAG_BATCH_SIZE", "8")
    get_settings.cache_clear()
    llm.reset_limiters()
    yield
    llm.reset_limiters()
    get_settings.cache_clear()


def topic(tid: str, name: str = "JSON web tokens", module: str = "Auth") -> Topic:
    return Topic(topic_id=tid, module=module, name=name, position=0, required_depth=2)


def seg(sid: str, text: str = "jwt tokens") -> Segment:
    return Segment(
        id=sid, video_id=sid.split("_")[0], start_s=0, end_s=60, text=text, source="window"
    )


async def run(
    topics: list[Topic], segs: list[Segment], cache: tag_mod.TagCache | None
) -> tuple[tag_mod.TagOutcome, list[tuple[list[str], list[str]]]]:
    """Returns the outcome and, per LLM call, (segment ids, topic ids) that were sent."""
    calls: list[tuple[list[str], list[str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        user = json.loads(request.content)["messages"][1]["content"]
        topic_ids = [
            ln.split(":")[0]
            for ln in user.split("<topics>\n")[1].split("\n</topics>")[0].split("\n")
        ]
        sent = json.loads(user.split("Segments:\n", 1)[1])
        calls.append(([s["segment_id"] for s in sent], topic_ids))
        body = {
            "segments": [
                {
                    "segment_id": s["segment_id"],
                    "tags": [{"topic_id": topic_ids[0], "depth": 2, "confidence": 0.9}],
                }
                for s in sent
            ]
        }
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps(body)}}],
                "usage": {"total_tokens": 10},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await tag_segments(client, topics, segs, cache=cache), calls


def to_cache(outcome: tag_mod.TagOutcome) -> dict[tuple[str, str, str], tuple[int, float] | None]:
    return {
        (e.segment_id, e.topic_hash, e.text_hash): None
        if e.depth is None
        else (e.depth, e.confidence)
        for e in outcome.new_entries
    }


@pytest.mark.anyio
async def test_cache_hit_skips_llm() -> None:
    first, calls = await run([topic("a")], [seg("v_00")], {})
    assert len(calls) == 1 and len(first.new_entries) == 1
    second, calls2 = await run([topic("a")], [seg("v_00")], to_cache(first))
    assert calls2 == [] and second.cache_hits == 1 and second.tokens == 0
    assert [(t.segment_id, t.topic_id, t.depth) for t in second.tags] == [("v_00", "a", 2)]


@pytest.mark.anyio
async def test_partial_hits_send_only_misses() -> None:
    first, _ = await run([topic("a")], [seg("v_00")], {})
    out, calls = await run(
        [topic("a"), topic("b", "Indexes", "DB")], [seg("v_00"), seg("v_01")], to_cache(first)
    )
    # v_00 only misses topic b; v_01 misses both -> two groups, never re-asks v_00 about a
    assert sorted((s, t) for s, t in calls) == [(["v_00"], ["b"]), (["v_01"], ["a", "b"])]
    assert out.cache_hits == 1


@pytest.mark.anyio
async def test_negatives_are_cached() -> None:
    topics = [topic("a"), topic("b", "Indexes", "DB")]
    first, _ = await run(topics, [seg("v_00")], {})
    # mock tags only the first topic; the other is a stored negative
    assert sorted(e.depth is None for e in first.new_entries) == [False, True]
    out, calls = await run(topics, [seg("v_00")], to_cache(first))
    assert calls == [] and out.cache_hits == 2 and len(out.tags) == 1


@pytest.mark.anyio
async def test_prompt_version_invalidates(monkeypatch: pytest.MonkeyPatch) -> None:
    first, _ = await run([topic("a")], [seg("v_00")], {})
    monkeypatch.setattr(tag_mod, "TAG_PROMPT_VERSION", "2")
    _, calls = await run([topic("a")], [seg("v_00")], to_cache(first))
    assert len(calls) == 1


@pytest.mark.anyio
async def test_text_change_misses() -> None:
    first, _ = await run([topic("a")], [seg("v_00", "one")], {})
    _, calls = await run([topic("a")], [seg("v_00", "two")], to_cache(first))
    assert len(calls) == 1


@pytest.mark.anyio
async def test_closed_vocabulary_across_plans() -> None:
    first, _ = await run([topic("old-7")], [seg("v_00")], {})
    out, calls = await run(
        [topic("new-1", "json  Web TOKENS!", "auth")], [seg("v_00")], to_cache(first)
    )
    assert calls == []
    assert [t.topic_id for t in out.tags] == ["new-1"]  # mapped to the current plan's id


@pytest.mark.anyio
async def test_no_cache_means_no_entries() -> None:
    out, calls = await run([topic("a")], [seg("v_00")], None)
    assert len(calls) == 1 and out.new_entries == ()


@pytest.mark.anyio
async def test_failed_batch_not_cached() -> None:
    def handler(_r: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "nope"}}], "usage": {"total_tokens": 1}}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        out = await tag_segments(client, [topic("a")], [seg("v_00")], cache={})
    assert out.failed_batches == 1 and out.new_entries == ()


def test_tag_cache_roundtrip(conn: db.Connection) -> None:
    entries = (
        tag_mod.CacheEntry("v_00", "h", "t", 2, 0.8),
        tag_mod.CacheEntry("v_01", "h", "t", None, 0.0),
    )
    _store_tag_cache(conn, entries)
    _store_tag_cache(conn, entries)  # idempotent upsert
    assert _load_tag_cache(conn, ["v_00", "v_01", "x"]) == {
        ("v_00", "h", "t"): (2, 0.8),
        ("v_01", "h", "t"): None,
    }


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Binary Search tutorial", "binary search algorithm"),
        ("What is  Recursion?", "recursion tutorial explained"),
        ("Introduction to Graphs for beginners", "graphs"),
        ("C++ templates tutorial", "c++ templates"),
    ],
)
def test_normalize_query_merges(a: str, b: str) -> None:
    assert normalize_query(a) == normalize_query(b)


def test_normalize_query_keeps_distinct_and_nonempty() -> None:
    assert normalize_query("c++ tutorial") != normalize_query("c tutorial")
    assert normalize_query("Tutorial") == "tutorial"
    assert cache_key(topic("a"), "en") == cache_key(topic("z", "json web tokens"), "en")
