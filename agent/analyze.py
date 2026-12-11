"""Channel analysis -> data/channel_profile.json (+ a readable report).

Pulls every upload of the channel, measures what performs (topics, titles,
durations, publish times), reads hooks from top transcripts, looks at the best
thumbnails with Gemini vision, and distils it all into the style profile the
script writer, thumbnail maker and scheduler follow.
"""
from __future__ import annotations

import json
import math
import statistics as st
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

from . import llm, youtube
from .config import DATA, ROOT, cfg

STOP = set("the a an of to in is it and for on you your this that what why how with are be was were if from at by as or i we".split())
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
COUNTRY_TZ = {"US": "America/New_York", "IN": "Asia/Kolkata", "GB": "Europe/London", "CA": "America/Toronto",
              "AU": "Australia/Sydney", "PH": "Asia/Manila", "PK": "Asia/Karachi", "NG": "Africa/Lagos",
              "DE": "Europe/Berlin", "BR": "America/Sao_Paulo", "ID": "Asia/Jakarta", "ZA": "Africa/Johannesburg"}


def _perf(v):  # views per day, damped so old videos aren't over-penalised
    return v["views"] / math.sqrt(v["age_days"])


def _bucket_scores(vids, key, tz):
    """Mean log-performance residual by publish weekday/hour (audience local time)."""
    if len(vids) < 6:
        return {}
    base = st.median(math.log1p(_perf(v)) for v in vids)
    agg = defaultdict(list)
    for v in vids:
        t = datetime.fromisoformat(v["published"]).astimezone(ZoneInfo(tz))
        agg[key(t)].append(math.log1p(_perf(v)) - base)
    return {str(k): {"lift": round(st.mean(x), 3), "n": len(x)} for k, x in agg.items()}


def stats(videos: list[dict], tz: str) -> dict:
    out = {}
    for kind, vids in (("long", [v for v in videos if not v["is_short"]]), ("short", [v for v in videos if v["is_short"]])):
        if not vids:
            continue
        ranked = sorted(vids, key=_perf, reverse=True)
        words = Counter(w for v in ranked[: max(10, len(ranked) // 4)] for w in
                        "".join(c if c.isalnum() else " " for c in v["title"].lower()).split() if w not in STOP and len(w) > 2)
        out[kind] = {
            "count": len(vids),
            "median_views": int(st.median(v["views"] for v in vids)),
            "max_views": max(v["views"] for v in vids),
            "median_seconds": int(st.median(v["seconds"] for v in vids)),
            "top_quartile_median_seconds": int(st.median(v["seconds"] for v in ranked[: max(1, len(ranked) // 4)])),
            "title_avg_chars": round(st.mean(len(v["title"]) for v in vids)),
            "title_pct_question": round(100 * sum("?" in v["title"] for v in vids) / len(vids)),
            "title_pct_number": round(100 * sum(any(c.isdigit() for c in v["title"]) for v in vids) / len(vids)),
            "top_title_words": words.most_common(25),
            "top": [{k: v[k] for k in ("id", "title", "views", "seconds", "published", "age_days")} for v in ranked[:15]],
            "bottom": [{k: v[k] for k in ("id", "title", "views")} for v in ranked[-8:]],
            "by_weekday": _bucket_scores(vids, lambda t: DAYS[t.weekday()], tz),
            "by_hour3": _bucket_scores(vids, lambda t: t.hour // 3 * 3, tz),
            "uploads_last_30d": sum(v["age_days"] <= 30 for v in vids),
        }
    return out


def _thumbs(top, n=6):
    imgs = []
    for v in top[:n]:
        try:
            url = f"https://i.ytimg.com/vi/{v['id']}/hqdefault.jpg"
            imgs.append((urllib.request.urlopen(url, timeout=20).read(), "image/jpeg"))
        except Exception:
            pass
    return imgs


def run(handles: list[str] | None = None, max_videos: int = 400) -> dict:
    """Study the reference channel(s); the profile is written for YOUR channel."""
    handles = handles or cfg.get("reference", {}).get("channels") or []
    if not handles:
        raise RuntimeError("add reference channels under reference.channels in config.yaml")
    chans, videos = [], []
    for h in handles:
        print(f"analysing reference {h} ...")
        ch = youtube.channel_by_handle(h)
        vids = youtube.channel_videos(ch, limit=max_videos)
        print(f"  {len(vids)} uploads")
        chans.append(ch)
        videos += vids
    ch = chans[0]

    tz = cfg["channel"].get("audience_timezone", "America/New_York")
    try:  # own channel with OAuth: use real audience geography
        countries = youtube.top_countries()
        if countries and countries[0][0] in COUNTRY_TZ:
            tz = COUNTRY_TZ[countries[0][0]]
    except Exception:
        countries = []

    s = stats(videos, tz)
    hooks = {}
    for kind in ("long", "short"):
        for v in s.get(kind, {}).get("top", [])[:8]:
            tr = youtube.transcript(v["id"])
            if tr:
                hooks[v["title"]] = " ".join(tr.split()[: 90 if kind == "long" else 60])
    sample = ""
    if s.get("long", {}).get("top"):
        sample = (youtube.transcript(s["long"]["top"][0]["id"]) or "")[:7000]

    raw = {"reference_channels": [{"title": c["snippet"]["title"], "description": c["snippet"].get("description", ""),
                                   "subscribers": c["statistics"].get("subscriberCount"), "views": c["statistics"].get("viewCount"),
                                   "videos": c["statistics"].get("videoCount")} for c in chans],
           "audience_timezone": tz, "top_countries": countries, "stats": s, "hooks_of_top_videos": hooks,
           "analysed_at": datetime.now().isoformat()}
    (DATA / "channel_analysis.json").write_text(json.dumps(raw, indent=2))

    thumbs = _thumbs(s.get("long", {}).get("top", []))
    default = json.loads((ROOT / "agent/default_profile.json").read_text())
    own = cfg["channel"].get("name") or "a new channel (name not chosen yet)"
    prompt = f"""You are a YouTube strategist. Below is hard data about successful REFERENCE channel(s) in a
niche. Write the STYLE PROFILE for a DIFFERENT, independent channel, "{own}", so an automated agent can make
new, ORIGINAL videos in the same niche at the same quality, using the formats, hooks, pacing and timing that
made the reference grow. Learn the formulas; never reuse the reference channel's name, catchphrases,
recurring series names, branding, scripts, titles or thumbnails. Where the template mentions the channel's
own identity (narrator, brand colours, tone), make it distinct from the reference.

Return JSON with exactly the keys of this template (replace every value with what the data shows;
keep lists rich and specific; numbers must come from the data):
{json.dumps({k: v for k, v in default.items() if not k.startswith('_')}, indent=1)}

Rules: "source" = "analysis". "content_pillars" = exactly these (the owner chose a broader mix than the
reference): {json.dumps([x["name"] + ": " + x["about"] for x in cfg.get("content", {}).get("pillars", [])])}.
"niche" and "audience" describe a Malayalam channel (Kerala + Gulf viewers) covering that mix. "long.target_minutes" = typical duration of TOP-performing long videos.
"short.target_seconds" likewise for shorts. "cadence" from recent upload frequency (keep or slightly raise it).
"example_titles" = 10 of the reference's best titles (style reference only, never reused). "top_hooks" =
the 6 best opening lines from the transcripts (style reference only). "thumbnail_rules" = what makes the attached
top thumbnails work (contrast, text size, composition), not their exact look. "brand" = a palette for "{own}"
that is clearly different from the reference thumbnails' colours.

CHANNEL DATA:
{json.dumps(raw, indent=1)[:60000]}

FULL TRANSCRIPT OF THE BEST LONG VIDEO (style/pacing reference):
{sample}
"""
    prof = llm.json_call(prompt, temperature=0.4, images=thumbs)
    prof["audience_timezone"] = tz
    prof["analysed_at"] = datetime.now().isoformat()
    prof["publish_lift"] = {k: {"by_weekday": v.get("by_weekday"), "by_hour3": v.get("by_hour3")} for k, v in s.items()}
    (DATA / "channel_profile.json").write_text(json.dumps(prof, indent=2))
    _report(raw, prof)
    print(f"  wrote data/channel_profile.json and data/analysis_report.md")
    return prof


def _report(raw, prof):
    L = ["# Reference channel analysis", ""]
    L += [f"- {c['title']}: {c['subscribers']} subscribers · {c['views']} views · {c['videos']} videos" for c in raw["reference_channels"]]
    L += ["", f"Audience timezone used: {raw['audience_timezone']}", ""]
    for kind, s in raw["stats"].items():
        L += [f"## {kind.title()} videos ({s['count']})",
              f"- median views {s['median_views']:,}, best {s['max_views']:,}",
              f"- median length {s['median_seconds']}s; top quartile {s['top_quartile_median_seconds']}s",
              f"- titles avg {s['title_avg_chars']} chars, {s['title_pct_question']}% questions, {s['title_pct_number']}% with numbers",
              "- top title words: " + ", ".join(w for w, _ in s["top_title_words"][:15]), "", "Top performers:"]
        L += [f"  - {v['views']:,} views — {v['title']} ({v['seconds']}s)" for v in s["top"][:10]]
        L += ["", f"Publish-day lift: {json.dumps(s['by_weekday'])}", f"Publish-hour lift: {json.dumps(s['by_hour3'])}", ""]
    L += ["## Derived style profile", "```json", json.dumps(prof, indent=2), "```"]
    (DATA / "analysis_report.md").write_text("\n".join(L))
