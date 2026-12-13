"""Script + shot list + metadata, written in the channel's style, then fact-checked."""
from __future__ import annotations

import json

from . import llm
from .config import cfg, profile

VISUALS = """Visual "type" values (all animated 3D, cinematic, dark background, glowing):
- planet {style: earth|rocky|gas|lava|ice|mars, rings: bool, atmosphere: "#hex", spin: 0.02-0.2}
- star {color: "#hex"}           - black_hole {color: "#hex"}     - galaxy {arms: 2-6, color, core}
- starfield {speed: 20-120}      (travel / warp through space)
- atom {nucleons, shells}        - dna {}                          - neural {nodes} (brain, networks, AI)
- wave {sources: 1|2} (quantum, light, sound, interference)        - cells {color, count} (microbes, cells, viruses)
- comparison {label_a, label_b, ratio, color_a, color_b} (B is ratio x bigger than A; size/scale reveals)
- timeline {events:[{label:"1905"},...]} (2-5 dated events)
- particles {} (abstract backdrop; use with a "big" or "chapter" overlay)
- image {image_prompt: "...", pan: in|out|left|right}  (AI-generated cinematic still, animated with slow
  camera moves; for places, landscapes, historic scenes, buildings, festivals, animals, plants, food, objects,
  inventions, spacecraft. Photoreal, dramatic lighting, no text, no real identifiable people.)
- blender {style} (optional photoreal hero planet shot; use at most once)
Every visual may add "camera": dolly_in|push_out|orbit|drift|rise|static and an "overlay":
  {style: "label", text: "<=6 words"} | {style: "big", text: "13.8 BILLION", sub: "years"} |
  {style: "chapter", text: "chapter title", sub: "CHAPTER 2"}"""


def _system(p):
    return f"""You are the head writer of a faceless science YouTube channel.
Niche: {p['niche']}
Audience: {p['audience']}
Tone: {p['tone']}
Narrator: {p['narrator']}
Retention techniques you always apply: {json.dumps(p['retention_techniques'])}
Proven hook formulas: {json.dumps(p['hook_formulas'])}
Top hooks from the channel (style reference only, never copy): {json.dumps(p.get('top_hooks', [])[:6])}
Title formulas: {json.dumps(p['title_formulas'])}. Title rules: {p['title_rules']}
Best titles (style reference only): {json.dumps(p.get('example_titles', [])[:10])}
Write narration for the ear: short sentences, concrete numbers, vivid analogies, second person.
Science must be accurate and current; flag uncertainty honestly ("scientists think...").
Never invent quotes, studies or numbers. For history, culture and local stories, separate documented fact
from legend or folklore ("the legend says...") and stay respectful of every community and religion."""


def write_long(topic: dict) -> dict:
    p = profile()
    minutes = p.get("long", {}).get("target_minutes") or cfg["production"]["long"]["target_minutes"]
    words = int(minutes * p.get("pacing_wpm", 150) * float(cfg["models"].get("voice_speed", 1.0)))  # faster voice = more words for the same length
    if llm.offline():
        return _demo(long=True)
    prompt = f"""Write a {minutes}-minute video (~{words} words of narration) about:
TOPIC: {topic['topic']}
ANGLE: {topic.get('angle', '')}
WORKING TITLE: {topic.get('working_title', '')}

Structure to follow: {json.dumps(p['long']['structure'])}

Break the narration into SCENES of 1-3 sentences (15-30 words, about 6-12 seconds each). Each scene gets
one visual. Change the visual type or camera on every scene; never the same type more than 2 scenes in a row.
Pick visuals that fit the topic: space/physics/biology topics lean on the 3D scenes; Kerala, history, places,
people, animals, nature and everyday-life topics lean on "image" scenes (up to 70%), mixed with timeline,
comparison, big-number and chapter cards so the motion never stops. Write image prompts that are specific and
authentic (real Kerala landscapes, architecture, dress and wildlife; no stereotypes, no real identifiable people). Start every chapter with a scene whose overlay style is "chapter".
Use "big" overlays for the most striking numbers. The first scene is the cold-open hook: the strongest
visual and the most shocking line. The final scene teases another video on the channel.

{VISUALS}

Return JSON:
{{"titles": ["5 title options, best first"],
  "thumbnail": {{"text": "2-4 WORDS", "accent_word": "one of those words", "image_prompt": "dramatic thumbnail art, no text",
                "scene": {{"type": "...", "params": {{}}}}}},
  "description": "first 2 lines are a hook that makes people click (shown above the fold), then a 3-5 sentence summary, then sources",
  "sources": ["real, checkable references"],
  "tags": ["15-25 tags"], "hashtags": ["#3 hashtags"],
  "pinned_comment": "a question that sparks debate in the comments",
  "chapters": ["chapter titles in order, first is 'Intro' style"],
  "scenes": [{{"chapter": 0, "narration": "...", "visual": {{"type": "...", "params": {{}}, "camera": "...", "overlay": null}}}}],
  "short_angles": ["{cfg['production']['shorts_per_long']} self-contained short ideas spun off this topic"]}}"""
    s = llm.json_call(prompt, system=_system(p), temperature=0.85)
    return localize(factcheck(s))


def write_short(topic: dict) -> dict:
    p = profile()
    secs = p.get("short", {}).get("target_seconds") or cfg["production"]["short"]["target_seconds"]
    if llm.offline():
        return _demo(long=False)
    prompt = f"""Write a YouTube Short (~{secs} seconds, ~{int(secs * 2.7 * float(cfg["models"].get("voice_speed", 1.0)))} words) about:
TOPIC: {topic['topic']}   ANGLE: {topic.get('angle', '')}
Structure: {json.dumps(p['short']['structure'])}
Scenes are 1 sentence each (2-4 seconds). Visual changes every scene. The first scene carries a
"label" overlay with the hook in <=6 words. The last line must flow back into the first line (loop).
Vertical 9:16 video, keep subjects centred.
{VISUALS}
Return JSON: {{"titles": ["3 options, <=50 chars"], "description": "1-2 lines + 3 hashtags incl. #shorts",
"tags": [...], "thumbnail": {{"text": "2-3 WORDS", "accent_word": "...", "scene": {{"type": "...", "params": {{}}}}}},
"scenes": [{{"narration": "...", "visual": {{...}}}}]}}"""
    s = llm.json_call(prompt, system=_system(p), temperature=0.9)
    return localize(factcheck(s))


def factcheck(script: dict) -> dict:
    """Second pass: a strict science editor fixes errors and overclaims, keeps the style."""
    rev = llm.json_call(f"""You are a strict science fact-checker and editor. Review this video script JSON.
Fix any factual error, outdated number, overclaim, invented study, misleading simplification, legend
presented as fact, or anything disrespectful to a community or religion, keeping
the tone, length and structure. Make sure titles and thumbnail text are paid off by the video (no
misleading clickbait). Return the same JSON with corrections applied plus a key "factcheck_notes" (list of
what you changed and why; empty if nothing).
{json.dumps(script)}""", temperature=0.2)
    if isinstance(rev, dict) and rev.get("scenes"):
        return rev
    return script


LANG_NAMES = {"ml": "Malayalam", "en": "English", "ta": "Tamil", "hi": "Hindi", "te": "Telugu", "kn": "Kannada"}


def localize(script: dict) -> dict:
    """Spoken language != subtitle language (e.g. Malayalam voice, English subtitles):
    keep each English line as the scene's "subtitle" and write the spoken "narration"
    in the target language, scene by scene so timing stays aligned."""
    spoken = cfg["channel"].get("language", "en")
    subs = cfg["channel"].get("subtitle_language", "en")
    if spoken == subs or all(sc.get("subtitle") for sc in script["scenes"]):
        return script
    lang = LANG_NAMES.get(spoken, spoken)
    lines = [{"i": i, "en": sc["narration"]} for i, sc in enumerate(script["scenes"])]
    out = llm.json_call(f"""You are the voice-over writer of a {lang} science YouTube channel for Malayali viewers
in Kerala and the Gulf. Rewrite each English line as natural, spoken {lang}, the way a popular Kerala
science YouTuber talks: conversational, vivid, easy to follow, not bookish or word-for-word. Technical
terms people normally say in English (black hole, DNA, galaxy) may stay in English, written in {lang} script.
Write numbers the way they are spoken (ലക്ഷം/കോടി where natural). Keep the meaning, every fact, the hook
and the suspense, and keep each line about as long when spoken as the English.
You may swap an analogy for one Kerala viewers know better (distances between Kerala towns, a coconut tree,
the Periyar); if you do, also rewrite "en" so the English subtitle matches what is said.
Return JSON {{"lines": [{{"i": 0, "en": "English subtitle", "spoken": "{lang} narration"}}]}}, one per input line, same order.
{json.dumps(lines, ensure_ascii=False)}""", temperature=0.6)["lines"]
    if len(out) != len(script["scenes"]):
        raise RuntimeError(f"translation returned {len(out)} lines for {len(script['scenes'])} scenes")
    for sc, o in zip(script["scenes"], out):
        sc["subtitle"], sc["narration"] = o["en"], o["spoken"]
    script["narration_language"] = spoken
    return script


def _demo(long: bool) -> dict:
    """Offline stand-in used when AGENT_OFFLINE=1 (pipeline testing without an API key)."""
    scenes = [
        ("If you fell into a black hole, the last thing you would ever see is the entire future of the universe.",
         {"type": "black_hole", "camera": "dolly_in", "overlay": {"style": "label", "text": "The last thing you'd see"}}),
        ("At least, that's what the math says.", {"type": "starfield", "params": {"speed": 90}}),
        ("Chapter one. The point of no return.", {"type": "particles", "overlay": {"style": "chapter", "text": "The Point of No Return", "sub": "CHAPTER 1"}}),
        ("The black hole at the centre of our galaxy weighs four million Suns.",
         {"type": "galaxy", "overlay": {"style": "big", "text": "4,000,000", "sub": "suns"}}),
        ("Yet if you shrank Earth to the same density, it would fit in the palm of your hand.",
         {"type": "comparison", "params": {"label_a": "Earth", "label_b": "Sun", "ratio": 9}}),
        ("Cross the event horizon and every path, in every direction, leads inward.", {"type": "black_hole", "camera": "orbit"}),
        ("And time itself starts to behave very strangely.", {"type": "wave", "params": {"sources": 2}}),
        ("But here is the part nobody tells you.", {"type": "planet", "params": {"style": "lava"}, "camera": "push_out"}),
    ]
    if not long:
        scenes = scenes[:2] + scenes[3:5]
    demo = {
        "titles": ["What Happens If You Fall Into a Black Hole?"],
        "thumbnail": {"text": "POINT OF NO RETURN", "accent_word": "RETURN", "scene": {"type": "black_hole", "params": {}}},
        "description": "Fall into a black hole and the universe ends before you hit the bottom. Here's why.\n\n(offline demo)",
        "sources": [], "tags": ["black hole", "space", "science"], "hashtags": ["#space", "#science", "#shorts"] if not long else ["#space", "#science"],
        "pinned_comment": "Would you take a one-way trip past the event horizon?",
        "chapters": ["The Fall", "The Point of No Return"],
        "scenes": [{"chapter": 0 if i < 2 else 1, "narration": n, "visual": v} for i, (n, v) in enumerate(scenes)],
        "short_angles": ["Spaghettification in 30 seconds"],
    }
    if cfg["channel"].get("language") == "ml" and cfg["channel"].get("subtitle_language", "en") != "ml":
        for sc in demo["scenes"]:
            sc["subtitle"], sc["narration"] = sc["narration"], _DEMO_ML.get(sc["narration"], sc["narration"])
    return demo


_DEMO_ML = {
    "If you fell into a black hole, the last thing you would ever see is the entire future of the universe.":
        "ഒരു ബ്ലാക്ക് ഹോളിലേക്ക് നിങ്ങൾ വീണാൽ, അവസാനമായി കാണുന്നത് ഈ പ്രപഞ്ചത്തിന്റെ മുഴുവൻ ഭാവിയുമായിരിക്കും.",
    "At least, that's what the math says.": "കുറഞ്ഞത്, ഗണിതം പറയുന്നത് അങ്ങനെയാണ്.",
    "Chapter one. The point of no return.": "ഒന്നാം ഭാഗം. തിരിച്ചുവരവില്ലാത്ത ബിന്ദു.",
    "The black hole at the centre of our galaxy weighs four million Suns.":
        "നമ്മുടെ ഗാലക്സിയുടെ നടുവിലുള്ള ബ്ലാക്ക് ഹോളിന് നാല്പത് ലക്ഷം സൂര്യന്മാരുടെ ഭാരമുണ്ട്.",
    "Yet if you shrank Earth to the same density, it would fit in the palm of your hand.":
        "പക്ഷേ ഭൂമിയെ അതേ സാന്ദ്രതയിലേക്ക് ചുരുക്കിയാൽ, അത് നിങ്ങളുടെ ഉള്ളംകൈയിൽ ഒതുങ്ങും.",
    "Cross the event horizon and every path, in every direction, leads inward.":
        "ഇവന്റ് ഹൊറൈസൺ കടന്നാൽ, ഏത് ദിശയിലേക്കുള്ള വഴിയും അകത്തേക്ക് മാത്രമേ പോകൂ.",
    "And time itself starts to behave very strangely.": "സമയം പോലും വളരെ വിചിത്രമായി പെരുമാറാൻ തുടങ്ങും.",
    "But here is the part nobody tells you.": "പക്ഷേ, ആരും നിങ്ങളോട് പറയാത്ത ഒരു ഭാഗമുണ്ട്.",
}
