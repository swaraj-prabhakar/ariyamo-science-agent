"""Topic ideation: brainstorm -> score -> pick, avoiding repeats.
Optionally grounded in this week's science news via Gemini's Google Search tool."""
from __future__ import annotations

import json

from . import llm, store
from .config import cfg, profile

SCENE_TYPES = "planet (earth/rocky/gas/lava/ice/mars), star, black_hole, galaxy, starfield, atom, dna, neural, wave, cells, comparison, timeline, big-number/chapter cards, AI-generated still images"


def _news() -> str:
    """Recent science news headlines via Google Search grounding (best effort)."""
    try:
        from google.genai import types
        r = llm.client().models.generate_content(
            model=cfg["models"]["text_fast"],
            contents="List 12 surprising science/space/biology discoveries or stories from the past 14 days, one line each with the source.",
            config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())]))
        return r.text
    except Exception as e:
        print(f"  (news grounding unavailable: {str(e)[:80]})")
        return ""


def pick(kind: str = "long", n_candidates: int = 15, use_news: bool = True) -> dict:
    p = profile()
    if llm.offline():
        return {"topic": "What would happen if you fell into a black hole", "angle": "second-person journey past the event horizon",
                "working_title": "What Happens If You Fall Into a Black Hole?"}
    news = _news() if use_news else ""
    past = store.past_topics()
    cands = llm.json_call(f"""Channel profile:
{json.dumps({k: p.get(k) for k in ('niche', 'audience', 'content_pillars', 'title_formulas', 'example_titles')}, indent=1)}

Brainstorm {n_candidates} {'long-form video' if kind == 'long' else 'YouTube Shorts'} topics for this channel.
Each must be (1) a genuine, verifiable science story, (2) carry a strong curiosity gap, (3) be visualisable
with these 3D scene types: {SCENE_TYPES}, (4) NOT overlap these past topics: {past[:150]}.
Mix evergreen ideas with timely ones from this news (if relevant): {news[:4000]}

Score each 1-10 on: curiosity, broad_appeal, visualisable, evergreen, novelty_vs_channel. Return JSON:
{{"candidates":[{{"topic":"...","angle":"the specific hook/angle","working_title":"...","scores":{{...}},"why":"..."}}]}}""",
                          fast=True, temperature=1.0)["candidates"]
    w = {"curiosity": 3, "broad_appeal": 2, "visualisable": 1.5, "evergreen": 1, "novelty_vs_channel": 1.5}
    for c in cands:
        c["score"] = sum(w.get(k, 1) * float(v) for k, v in c.get("scores", {}).items())
    cands.sort(key=lambda c: c["score"], reverse=True)
    print("  topic shortlist:\n" + "\n".join(f"   {c['score']:.0f}  {c['working_title']}" for c in cands[:5]))
    return cands[0]
