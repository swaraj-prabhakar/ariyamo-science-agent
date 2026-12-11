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


def _windows(kind: str, day0: datetime, horizon_days: int) -> list[datetime]:
    """The configured weekly timetable, expanded over the horizon (audience-local time)."""
    sc = cfg["schedule"]
    out = []
    for d in range(horizon_days + 1):
        day = day0 + timedelta(days=d)
        if kind == "long":
            hours = [h for wd, h in sc["long_windows"] if DAYS.index(wd) == day.weekday()]
        else:
            hours = list(sc["short_windows"])
        out += [day.replace(hour=h, minute=0, second=0, microsecond=0) for h in hours]
    return sorted(out)


def next_slots(kind: str, n: int = 1, start: datetime | None = None, horizon_days: int = 28) -> list[datetime]:
    """Next n free publish slots, in order. Slots come from the weekly timetable in
    config.yaml (long_windows / short_windows); if a week has more windows than
    long_per_week (or a day more than shorts_per_day), the best-scoring ones win."""
    tz = _tz()
    now = (start or datetime.now(tz)).astimezone(tz)
    earliest = now + timedelta(hours=3)  # give YouTube time to process HD
    sc = cfg["schedule"]
    gap = timedelta(hours=sc["min_hours_between_posts"])
    booked = [datetime.fromisoformat(t).astimezone(tz) for t, k in store.booked_slots() if k == kind]
    day0 = now.replace(hour=0, minute=0, second=0, microsecond=0)

    # keep the best `quota` windows per week (long) or per day (short)
    per = (lambda dt: dt.isocalendar()[:2]) if kind == "long" else (lambda dt: dt.date())
    quota = sc["long_per_week"] if kind == "long" else sc["shorts_per_day"]
    groups: dict = {}
    for w in _windows(kind, day0, horizon_days):
        groups.setdefault(per(w), []).append(w)
    slots = []
    for ws in groups.values():
        slots += sorted(sorted(ws, key=lambda w: -_score(kind, w))[:quota])
    slots.sort()

    picked: list[datetime] = []
    for w in slots:
        if len(picked) >= n:
            break
        if w < earliest or any(abs(w - b) < gap for b in booked + picked):
            continue
        picked.append(w)
    return picked
