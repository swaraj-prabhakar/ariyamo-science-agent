"""Best-time scheduling.

Score = prior (proven windows: 2-3 h before the audience's evening peak, weekend
late mornings) + the channel's own measured lift by publish weekday / hour,
taken from `analyze` once buckets have enough videos. Slots respect the cadence,
already-booked posts and a minimum gap.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import store
from .config import cfg, profile

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _tz():
    return ZoneInfo(profile().get("audience_timezone") or cfg["channel"]["audience_timezone"])


def _lift(kind, day, hour):
    pl = profile().get("publish_lift", {}).get(kind, {}) or {}
    s = 0.0
    d = (pl.get("by_weekday") or {}).get(DAYS[day])
    if d and d["n"] >= 3:
        s += max(-1, min(1, d["lift"]))
    h = (pl.get("by_hour3") or {}).get(str(hour // 3 * 3))
    if h and h["n"] >= 3:
        s += max(-1, min(1, h["lift"]))
    return s


def _score(kind, dt):
    sc = cfg["schedule"]
    if kind == "long":
        prior = 1.0 if any(DAYS[dt.weekday()] == d and dt.hour == h for d, h in sc["long_windows"]) else 0.0
        lo, hi = sc.get("long_prime_hours", [17, 20])
        prior += 0.4 if lo <= dt.hour <= hi else 0.25 if dt.weekday() >= 5 and 10 <= dt.hour <= 13 else 0
    else:
        prior = 1.0 if dt.hour in sc["short_windows"] else 0.4 if 11 <= dt.hour <= 21 else 0
    lift = _lift(kind, dt.weekday(), dt.hour) if sc.get("use_reference_timing") else 0.0
    return prior + 0.8 * lift


def next_slots(kind: str, n: int = 1, start: datetime | None = None, horizon_days: int = 21) -> list[datetime]:
    tz = _tz()
    now = (start or datetime.now(tz)).astimezone(tz)
    earliest = now + timedelta(hours=3)  # give YouTube time to process HD
    booked = [(datetime.fromisoformat(t).astimezone(tz), k) for t, k in store.booked_slots()]
    gap = timedelta(hours=cfg["schedule"]["min_hours_between_posts"])
    if kind == "long":
        spacing = timedelta(days=max(1.0, 7 / max(1, cfg["schedule"]["long_per_week"]) * 0.75))
    else:
        spacing = timedelta(hours=max(4, 24 / max(1, cfg["schedule"]["shorts_per_day"]) * 0.6))
    day0 = now.replace(minute=0, second=0, microsecond=0)
    picked: list[datetime] = []
    while len(picked) < n:
        taken = [t for t, _ in booked] + picked
        same = [t for t, k in booked if k == kind] + picked
        best = None
        for h in range(horizon_days * 24):
            dt = day0 + timedelta(hours=h)
            if dt < earliest or any(abs(dt - b) < gap for b in taken) or any(abs(dt - p) < spacing for p in same):
                continue
            s = _score(kind, dt) - h / (24 * horizon_days) * 0.5  # prefer sooner among equals
            if best is None or s > best[0]:
                best = (s, dt)
        if not best:
            break
        picked.append(best[1])
    return sorted(picked)
