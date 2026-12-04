import random

import pytest

from pipeline.score import engagement, popularity, quality_scores
from schemas import Video


def _video(vid: str, views: int, likes: int, has_transcript: bool = False) -> Video:
    return Video(
        id=vid,
        title=vid,
        channel_id="c",
        channel_title="C",
        duration_s=600,
        views=views,
        likes=likes,
        published_at=None,
        description="",
        has_transcript=has_transcript,
    )


def test_popularity_absolute_log_scale() -> None:
    assert popularity(0) == 0.0
    assert popularity(999) == 0.0
    assert popularity(31_622) == pytest.approx(0.5, abs=1e-3)
    assert popularity(1_000_000) == pytest.approx(1.0, abs=1e-6)
    assert popularity(50_000_000) == 1.0


def test_engagement_small_sample_cannot_win() -> None:
    tiny = engagement(3, 10)  # 30% raw like rate on 10 views
    solid = engagement(30_000, 1_000_000)  # 3% on 1M views
    assert tiny < solid
    assert engagement(0, 0) == pytest.approx(0.25)  # prior rate 1% / full 4%
    assert engagement(10**6, 10**6) == 1.0
    assert engagement(500, 100) == engagement(100, 100)  # likes capped at views


def test_best_of_bad_pool_is_not_top_score() -> None:
    weak = quality_scores([_video("a", 200, 5), _video("b", 300, 6)])
    strong = quality_scores([_video("c", 2_000_000, 80_000)])
    assert max(weak.values()) < 1.0
    assert strong["c"] > max(weak.values()) + 0.4


def test_score_independent_of_pool() -> None:
    alone = quality_scores([_video("a", 50_000, 1500)])["a"]
    mixed = quality_scores([_video("a", 50_000, 1500), _video("b", 10, 9)])["a"]
    assert alone == mixed


def test_exact_value() -> None:
    # views 1M -> pop 1.0; likes 30k -> rate (30000+10)/(1001000) / .04 = .7495; captions 1.0
    q = quality_scores([_video("a", 1_000_000, 30_000, True)])["a"]
    assert q == pytest.approx(0.5 + 0.4 * (30_010 / 1_001_000 / 0.04) + 0.3 + 0.2 + 0.1)


def test_captions_term() -> None:
    q = quality_scores([_video("a", 100, 10, True), _video("b", 100, 10, False)])
    assert q["a"] - q["b"] == pytest.approx(0.03)


def test_zero_views_and_empty_pool() -> None:
    assert quality_scores([]) == {}
    q = quality_scores([_video("a", 0, 0), _video("b", 10_000, 300)])
    assert q["a"] < q["b"]


def test_bounds() -> None:
    rng = random.Random(1)  # noqa: S311 - seeded test data
    pool = []
    for i in range(200):
        views = rng.randint(0, 10_000_000)
        pool.append(_video(f"v{i}", views, rng.randint(0, views), rng.random() < 0.5))
    for value in quality_scores(pool).values():
        assert 0.5 <= value <= 1.5
