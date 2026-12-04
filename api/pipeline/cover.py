"""Greedy weighted set cover over segments (PRD §9.3-9.5). Pure function: no I/O, DB or LLM.

Rules not fixed by the PRD:
- A segment's depth for a topic is the max depth among its covering tags for that topic.
- Beginner +20%: if any still-uncovered topic the segment would cover is covered via depth 3,
  its `duration_min / q` term is multiplied by 1.2 (the switch penalty is not scaled).
- A video missing from `quality` gets q = 1.0.
- Ties on gain/cost go to the lowest segment id.
- Depth fallback: a topic with no confident tag at its required depth is covered by its deepest
  confident tag instead (the output TopicRef then carries that lower depth).
- Minimum watch time: in the cost, a segment counts as at least `min_topic_minutes` long; after
  pruning, each pick is extended with adjacent segments of its video (topic-tagged neighbour
  first, else the following one) until it reaches `min_topic_minutes`, the video runs out, or
  the budget is used up (the last step may take part of a segment).
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from schemas import (
    CoverResult,
    Depth,
    Level,
    PlannedRange,
    Segment,
    Tag,
    Topic,
    TopicRef,
    UncoveredReason,
    UncoveredTopic,
)

SWITCH_PENALTY_MIN = 2.0
BEGINNER_DEEP_MULTIPLIER = 1.2
DEFAULT_QUALITY = 1.0
_MIN_COST = 1e-9


@dataclass
class _Cand:
    seg: Segment
    minutes: float
    covers: dict[str, Depth]  # topic_id -> max covering depth


def _cand_sort_key(seg: Segment) -> tuple[str, int, str]:
    """Natural sort key so `_99` sorts before `_100` on tie-breaks."""
    if "_" in seg.id:
        suffix = seg.id.rsplit("_", 1)[1]
        if suffix.isdigit():
            return (seg.video_id, int(suffix), seg.id)
    return (seg.video_id, 0, seg.id)


def _incremental_seconds(intervals: list[tuple[int, int]], start_s: int, end_s: int) -> int:
    """Seconds in [start_s, end_s) not already covered by sorted disjoint `intervals`."""
    if end_s <= start_s:
        return 0
    added = end_s - start_s
    for istart, iend in intervals:
        if iend <= start_s:
            continue
        if istart >= end_s:
            break
        overlap = min(end_s, iend) - max(start_s, istart)
        if overlap > 0:
            added -= overlap
    return added


def _add_interval(
    intervals: list[tuple[int, int]], start_s: int, end_s: int
) -> list[tuple[int, int]]:
    """Insert [start_s, end_s) into sorted disjoint `intervals`, merging overlaps."""
    if end_s <= start_s:
        return intervals
    merged: list[tuple[int, int]] = []
    inserted = False
    for istart, iend in intervals:
        if iend < start_s:
            merged.append((istart, iend))
        elif end_s < istart:
            if not inserted:
                merged.append((start_s, end_s))
                inserted = True
            merged.append((istart, iend))
        else:
            start_s = min(start_s, istart)
            end_s = max(end_s, iend)
    if not inserted:
        merged.append((start_s, end_s))
    return merged


def _candidates(
    topics: dict[str, Topic],
    segments: list[Segment],
    tags: list[Tag],
    confidence_min: float,
    fallback_tags: Sequence[Tag] = (),
) -> tuple[list[_Cand], set[str]]:
    """Build covering candidates and the set of topics with any confident tag.

    A topic whose deepest confident tag is below its required depth is covered at that depth.
    """
    seg_by_id = {s.id: s for s in segments}
    confident = [
        t
        for t in tags
        if t.topic_id in topics and t.segment_id in seg_by_id and t.confidence >= confidence_min
    ]
    best_depth: dict[str, int] = {}
    for tag in confident:
        best_depth[tag.topic_id] = max(best_depth.get(tag.topic_id, 0), tag.depth)
    covers: dict[str, dict[str, Depth]] = defaultdict(dict)
    tagged: set[str] = set(best_depth)
    for tag in confident:
        needed = min(topics[tag.topic_id].required_depth, best_depth[tag.topic_id])
        if tag.depth >= needed:
            prev = covers[tag.segment_id].get(tag.topic_id, 0)
            if tag.depth > prev:
                covers[tag.segment_id][tag.topic_id] = tag.depth
    for tag in fallback_tags:  # last resort, any confidence, only where nothing else exists
        if tag.topic_id in topics and tag.topic_id not in tagged and tag.segment_id in seg_by_id:
            if tag.depth > covers[tag.segment_id].get(tag.topic_id, 0):
                covers[tag.segment_id][tag.topic_id] = tag.depth
    cands = [
        _Cand(seg_by_id[sid], max(seg_by_id[sid].end_s - seg_by_id[sid].start_s, 0) / 60, cov)
        for sid, cov in sorted(covers.items(), key=lambda kv: _cand_sort_key(seg_by_id[kv[0]]))
    ]
    return cands, tagged


def _greedy(
    cands: list[_Cand],
    uncovered: set[str],
    quality: dict[str, float],
    beginner: bool,
    budget_minutes: float | None,
    min_minutes: float = 0.0,
) -> list[_Cand]:
    """Pick segments by max new_covered / cost until nothing that fits gains anything."""
    picked: list[_Cand] = []
    picked_ids: set[str] = set()
    picked_videos: set[str] = set()
    chosen_intervals: dict[str, list[tuple[int, int]]] = defaultdict(list)
    total_s = 0
    budget_s = None if budget_minutes is None else budget_minutes * 60.0
    while uncovered:
        best: _Cand | None = None
        best_ratio = 0.0
        for c in cands:
            if c.seg.id in picked_ids:
                continue
            new = uncovered.intersection(c.covers)
            if not new:
                continue
            if budget_s is not None:
                delta_s = _incremental_seconds(
                    chosen_intervals[c.seg.video_id], c.seg.start_s, c.seg.end_s
                )
                if total_s + delta_s > budget_s:
                    continue
            base = max(c.minutes, min_minutes) / quality.get(c.seg.video_id, DEFAULT_QUALITY)
            if beginner and any(c.covers[t] == 3 for t in new):
                base *= BEGINNER_DEEP_MULTIPLIER
            switch = 0.0 if c.seg.video_id in picked_videos else SWITCH_PENALTY_MIN
            ratio = len(new) / max(base + switch, _MIN_COST)
            if ratio > best_ratio:
                best, best_ratio = c, ratio
        if best is None:
            break
        picked.append(best)
        picked_ids.add(best.seg.id)
        picked_videos.add(best.seg.video_id)
        uncovered -= best.covers.keys()
        if budget_s is not None:
            vid = best.seg.video_id
            total_s += _incremental_seconds(chosen_intervals[vid], best.seg.start_s, best.seg.end_s)
            chosen_intervals[vid] = _add_interval(
                chosen_intervals[vid], best.seg.start_s, best.seg.end_s
            )
    return picked


def _prune(picked: list[_Cand]) -> list[_Cand]:
    """Reverse pass: drop picks whose topics are all covered by other kept picks."""
    count: dict[str, int] = defaultdict(int)
    for c in picked:
        for t in c.covers:
            count[t] += 1
    keep = list(picked)
    for c in reversed(picked):
        if all(count[t] >= 2 for t in c.covers):
            keep.remove(c)
            for t in c.covers:
                count[t] -= 1
    return keep


def _extend(
    picked: list[_Cand],
    segments: list[Segment],
    tags: list[Tag],
    min_minutes: float,
    budget_minutes: float | None,
) -> list[_Cand]:
    """Grow each pick with adjacent same-video segments up to `min_minutes`, within budget."""
    min_s = min_minutes * 60.0
    if min_s <= 0 or not picked:
        return picked
    by_video: dict[str, list[Segment]] = defaultdict(list)
    for seg in segments:
        by_video[seg.video_id].append(seg)
    for segs in by_video.values():
        segs.sort(key=lambda s: (s.start_s, s.end_s, s.id))
    seg_topics: dict[str, set[str]] = defaultdict(set)
    for tag in tags:
        seg_topics[tag.segment_id].add(tag.topic_id)

    intervals: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for c in picked:
        vid = c.seg.video_id
        intervals[vid] = _add_interval(intervals[vid], c.seg.start_s, c.seg.end_s)
    used_s = sum(e - s for ivs in intervals.values() for s, e in ivs)
    budget_s = None if budget_minutes is None else budget_minutes * 60.0

    out: list[_Cand] = []
    for c in picked:
        vid = c.seg.video_id
        start, end = c.seg.start_s, c.seg.end_s
        segs = by_video.get(vid, [])
        left = [s for s in segs if s.end_s <= start]  # nearest last
        right = [s for s in segs if s.start_s >= end]  # nearest first
        while end - start < min_s and (left or right):
            lo, hi = (left[-1] if left else None), (right[0] if right else None)
            if hi is not None and (lo is None or c.covers.keys() & seg_topics[hi.id]):
                pick_right = True
            elif lo is not None and c.covers.keys() & seg_topics[lo.id]:
                pick_right = False
            else:
                pick_right = hi is not None
            nxt = right.pop(0) if pick_right else left.pop()
            new_start, new_end = (start, nxt.end_s) if pick_right else (nxt.start_s, end)
            delta = _incremental_seconds(intervals[vid], new_start, new_end) - (
                _incremental_seconds(intervals[vid], start, end)
            )
            if budget_s is not None and used_s + delta > budget_s:
                room = int(budget_s - used_s)
                if room > 0:  # extend as far as fits, then stop
                    new_start, new_end = (start, end + room) if pick_right else (start - room, end)
                    delta = _incremental_seconds(intervals[vid], new_start, new_end) - (
                        _incremental_seconds(intervals[vid], start, end)
                    )
                    if used_s + delta <= budget_s:
                        start, end = new_start, new_end
                        used_s += delta
                break
            start, end = new_start, new_end
            used_s += delta
        intervals[vid] = _add_interval(intervals[vid], start, end)
        seg = c.seg.model_copy(update={"start_s": start, "end_s": end})
        out.append(_Cand(seg, (end - start) / 60, c.covers))
    return out


def _merge(picked: list[_Cand], topics: dict[str, Topic]) -> list[PlannedRange]:
    """Merge adjacent/overlapping picks of the same video and order by syllabus position."""
    by_video: dict[str, list[_Cand]] = defaultdict(list)
    for c in picked:
        by_video[c.seg.video_id].append(c)
    groups: list[tuple[str, int, int, dict[str, Depth]]] = []
    for vid, cs in by_video.items():
        cs.sort(key=lambda c: (c.seg.start_s, c.seg.end_s))
        cur: tuple[str, int, int, dict[str, Depth]] | None = None
        for c in cs:
            if cur is not None and c.seg.start_s <= cur[2]:
                merged = dict(cur[3])
                for t, d in c.covers.items():
                    merged[t] = max(merged.get(t, d), d)
                cur = (vid, cur[1], max(cur[2], c.seg.end_s), merged)
            else:
                if cur is not None:
                    groups.append(cur)
                cur = (vid, c.seg.start_s, c.seg.end_s, dict(c.covers))
        if cur is not None:
            groups.append(cur)
    groups.sort(key=lambda g: (min(topics[t].position for t in g[3]), g[0], g[1]))
    return [
        PlannedRange(
            video_id=vid,
            start_s=start,
            end_s=end,
            topics=[
                TopicRef(topic_id=t, name=topics[t].name, depth=d)
                for t, d in sorted(cov.items(), key=lambda kv: topics[kv[0]].position)
            ],
        )
        for vid, start, end, cov in groups
    ]


def cover(
    topics: list[Topic],
    segments: list[Segment],
    tags: list[Tag],
    quality: dict[str, float],
    level: Level,
    budget_minutes: float | None,
    confidence_min: float,
    min_topic_minutes: float = 0.0,
    fallback_tags: Sequence[Tag] = (),
) -> CoverResult:
    """Smallest-cost set of ranges covering the plan topics, in syllabus order.

    `Topic.required_depth` decides coverage; `level` only toggles the beginner +20% rule.
    `budget_minutes=None` means unlimited. `min_topic_minutes` floors each pick's cost and
    extends each picked range toward that length (0 disables both). `fallback_tags` (e.g.
    title matches) count at any confidence, only for topics with no confident regular tag.
    """
    by_id = {t.topic_id: t for t in topics}
    cands, tagged = _candidates(by_id, segments, tags, confidence_min, fallback_tags)
    picked = _greedy(
        cands, set(by_id), quality, level == "beginner", budget_minutes, min_topic_minutes
    )
    kept = _extend(_prune(picked), segments, tags, min_topic_minutes, budget_minutes)
    ranges = _merge(kept, by_id)

    covered = {t for c in picked for t in c.covers}
    coverable = {t for c in cands for t in c.covers}
    uncovered: list[UncoveredTopic] = []
    for t in sorted(topics, key=lambda t: t.position):
        if t.topic_id in covered:
            continue
        reason: UncoveredReason
        if t.topic_id in coverable:
            reason = "over budget"
        elif t.topic_id in tagged:
            reason = "below required depth"
        else:
            reason = "no candidates found"
        uncovered.append(
            UncoveredTopic(topic_id=t.topic_id, name=t.name, module=t.module, reason=reason)
        )
    return CoverResult(ranges=ranges, uncovered=uncovered)
