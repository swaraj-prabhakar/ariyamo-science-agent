"""Topic ideation across the channel's content pillars (Kerala, world mysteries,
nature, the human body, space, everyday science): choose the pillar the recent
mix is shortest of, brainstorm -> score -> pick, avoiding repeats. Optionally
grounded in recent news via Gemini's Google Search tool."""
from __future__ import annotations

import json

from . import llm, store
from .config import cfg, profile

SCENE_TYPES = "AI-generated cinematic images (places, people, history, animals, objects), planet (earth/rocky/gas/lava/ice/mars), star, black_hole, galaxy, starfield, atom, dna, neural, wave, cells, comparison, timeline, big-number/chapter cards"


def pillars() -> list[dict]:
    return cfg.get("content", {}).get("pillars") or [{"name": x, "weight": 1, "about": x} for x in profile()["content_pillars"]]


def next_pillar() -> dict:
    """The pillar furthest below its target share among the last few videos."""
    ps = pillars()
    recent = store.recent_pillars(cfg.get("content", {}).get("recent_window", 12))
    total_w = sum(p["weight"] for p in ps)
    def deficit(p):
        target = p["weight"] / total_w
        have = recent.count(p["name"]) / len(recent) if recent else 0
        last = 0.15 if recent and recent[0] == p["name"] else 0  # avoid back-to-back repeats
        return target - have - last
    return max(ps, key=deficit)


def _news(pillar: dict) -> str:
    """Recent news for this pillar via Google Search grounding (best effort)."""
    try:
        from google.genai import types
        llm._pace("text_fast")
        r = llm.client().models.generate_content(
            model=llm.model("text_fast"),
            contents=f"List 12 surprising, verifiable stories or discoveries from the past 30 days about: {pillar['about']}. "
                     "One line each with the source.",
            config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())]))
        return r.text
    except Exception as e:
        print(f"  (news grounding unavailable: {str(e)[:80]})")
        return ""


def pick(kind: str = "long", n_candidates: int = 15, use_news: bool = True, pillar: dict | None = None) -> dict:
    p = profile()
    pillar = pillar or next_pillar()
    print(f"  pillar: {pillar['name']}")
    if llm.offline():
        return {"topic": "What would happen if you fell into a black hole", "angle": "second-person journey past the event horizon",
                "working_title": "What Happens If You Fall Into a Black Hole?", "pillar": pillar["name"]}
    news = _news(pillar) if use_news else ""
    past = store.past_topics()
    cands = llm.json_call(f"""Channel profile:
{json.dumps({**{k: p.get(k) for k in ('niche', 'audience', 'title_formulas', 'example_titles')}, 'content_pillars': [x['name'] for x in pillars()]}, indent=1)}

Brainstorm {n_candidates} {'long-form video' if kind == 'long' else 'YouTube Shorts'} topics for this channel,
ALL in this content pillar: "{pillar['name']}" ({pillar['about']}).
Each must be (1) a genuine, verifiable true story or fact (legends only when clearly framed as legend),
(2) carry a strong curiosity gap for Malayali viewers, (3) be visualisable with: {SCENE_TYPES},
(4) NOT overlap these past topics: {past[:150]}. Avoid gore, tragedy-bait and communal or political controversy.
Mix evergreen ideas with timely ones from this news (if relevant): {news[:4000]}

Score each 1-10 on: curiosity, broad_appeal, visualisable, evergreen, novelty_vs_channel. Return JSON:
{{"candidates":[{{"topic":"...","angle":"the specific hook/angle","working_title":"...","scores":{{...}},"why":"..."}}]}}""",
                          fast=True, temperature=1.0)["candidates"]
    w = {"curiosity": 3, "broad_appeal": 2, "visualisable": 1.5, "evergreen": 1, "novelty_vs_channel": 1.5}
    for c in cands:
        c["score"] = sum(w.get(k, 1) * float(v) for k, v in c.get("scores", {}).items())
    cands.sort(key=lambda c: c["score"], reverse=True)
    for c in cands:
        c["pillar"] = pillar["name"]
    print("  topic shortlist:\n" + "\n".join(f"   {c['score']:.0f}  {c['working_title']}" for c in cands[:5]))
    return cands[0]
