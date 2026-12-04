"""Video quality score q(s) (PRD §9.2). Pure computation, no I/O.

Every term is on an absolute [0, 1] scale, so a pool of weak videos no longer gets a
top-scoring "best of the bad" video: a 300-view upload scores low wherever it appears.
"""

import math

from schemas import Video

W_ENGAGEMENT = 0.4
W_POPULARITY = 0.3
W_RECENCY = 0.2
W_CAPTIONS = 0.1
RECENCY_V0 = 1.0  # constant in v0
CAPTIONS_REAL = 1.0
CAPTIONS_METADATA_ONLY = 0.7

# Popularity: log10(views + 1) mapped linearly from 1k views (0.0) to 1M views (1.0).
POPULARITY_LOG_MIN = 3.0
POPULARITY_LOG_SPAN = 3.0

# Engagement: like rate shrunk toward a prior, so a tiny sample (3 likes / 10 views) cannot
# win; the prior counts as PRIOR_VIEWS views at PRIOR_RATE likes per view.
PRIOR_VIEWS = 1000
PRIOR_RATE = 0.01
ENGAGEMENT_FULL_RATE = 0.04  # a smoothed like rate at or above this scores 1.0


def _clamp01(x: float) -> float:
    return min(1.0, max(0.0, x))


def popularity(views: int) -> float:
    """Absolute log-scale popularity in [0, 1]: <=1k views -> 0, >=1M views -> 1."""
    return _clamp01((math.log10(max(views, 0) + 1) - POPULARITY_LOG_MIN) / POPULARITY_LOG_SPAN)


def engagement(likes: int, views: int) -> float:
    """Smoothed like rate scaled to [0, 1]; small samples are pulled toward PRIOR_RATE."""
    views = max(views, 0)
    likes = min(max(likes, 0), views)
    rate = (likes + PRIOR_RATE * PRIOR_VIEWS) / (views + PRIOR_VIEWS)
    return _clamp01(rate / ENGAGEMENT_FULL_RATE)


def quality_scores(videos: list[Video]) -> dict[str, float]:
    """Return q per video id, in [0.5, 1.5]. Independent of the rest of the pool."""
    scores: dict[str, float] = {}
    for video in videos:
        c = CAPTIONS_REAL if video.has_transcript else CAPTIONS_METADATA_ONLY
        scores[video.id] = 0.5 + (
            W_ENGAGEMENT * engagement(video.likes, video.views)
            + W_POPULARITY * popularity(video.views)
            + W_RECENCY * RECENCY_V0
            + W_CAPTIONS * c
        )
    return scores
