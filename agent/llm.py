"""Thin wrapper over the Google AI Studio (Gemini API) SDK: text/JSON, vision,
speech (TTS) and image generation. Set GEMINI_API_KEY in .env.

When no key is set and AGENT_OFFLINE=1, callers fall back to local stubs so
the render pipeline can be exercised without network access.
"""
from __future__ import annotations

import json
import os
import re
import time

from .config import cfg, gemini_key

_client = None


def offline() -> bool:
    return not gemini_key() and os.getenv("AGENT_OFFLINE") == "1"


def client():
    global _client
    if _client is None:
        key = gemini_key()
        if not key:
            raise RuntimeError("GEMINI_API_KEY is not set (get one at https://aistudio.google.com/apikey). "
                               "Set AGENT_OFFLINE=1 to test the pipeline with stubs.")
        from google import genai
        from google.genai import types
        # google-genai 3.x talks to the stable v1 API by default, which rejects speech
        # (TTS) and image options and hides preview models. AI Studio features live on v1beta.
        _client = genai.Client(api_key=key, http_options=types.HttpOptions(api_version="v1beta"))
    return _client


_models_cache: list[str] | None = None
_model_choice: dict[str, str] = {}

# what each role needs from a model name: (must contain, must not contain, preferred words)
_ROLES = {
    "text":      ((), ("tts", "image", "embed", "audio", "live", "veo", "imagen", "lyria", "aqa", "gemma", "robotics", "computer"), ("pro",)),
    "text_fast": ((), ("tts", "image", "embed", "audio", "live", "veo", "imagen", "lyria", "aqa", "gemma", "robotics", "computer"), ("flash",)),
    "image":     (("image",), ("tts", "embed", "imagen"), ("flash",)),
    "tts":       (("tts",), (), ("flash",)),
}


def available_models() -> list[str]:
    global _models_cache
    if _models_cache is None:
        _models_cache = [m.name.split("/")[-1] for m in client().models.list()]
    return _models_cache


def _rank(n, prefer):
    ver = [int(x) if x.isdigit() else 0 for x in re.findall(r"\d+", n)[:2]]
    return (ver, any(w in n for w in prefer), "lite" not in n, "preview" not in n and "exp" not in n, -len(n))


def models_for(role: str) -> list[str]:
    need, avoid, prefer = _ROLES[role]
    names = [n for n in available_models()
             if n.startswith("gemini") and all(w in n for w in need) and not any(w in n for w in avoid)]
    if role == "text":
        names = [n for n in names if "pro" in n] or [n for n in names if "flash" in n] or names
    if role == "text_fast":
        names = [n for n in names if "flash" in n] or names
    ranked = sorted(set(names), key=lambda n: _rank(n, prefer), reverse=True)
    return [n for n in ranked if "lite" not in n] + [n for n in ranked if "lite" in n]  # lite = last resort


def model(role: str) -> str:
    """The model set in config.yaml for this role if your key can use it, else the newest
    suitable one AI Studio offers (Google retires old models for new keys)."""
    if role in _model_choice:
        return _model_choice[role]
    want = cfg["models"][role]
    try:
        avail = models_for(role)
        listed = available_models()
    except Exception:
        avail, listed = [], []
    pick = want if (not avail or want in listed) else avail[0]
    if pick != want:
        print(f"  model {want} not available to this key; using {pick} for {role}")
    _model_choice[role] = pick
    return pick


class DailyQuota(RuntimeError):
    """AI Studio's per-day request quota for a model is used up; it resets at midnight Pacific time."""


# Requests per minute we allow ourselves per role. Defaults sit under AI Studio's free tier;
# raise them in config.yaml (gemini_rpm) once billing is on. A per-minute 429 lowers them for the run.
_RPM_DEFAULT = {"text": 8, "text_fast": 8, "tts": 3, "image": 2}
_last_call: dict[str, float] = {}
_rpm: dict[str, float] = {}


def _pace(role: str):
    """Space requests so a role never goes over its requests-per-minute."""
    rpm = _rpm.get(role) or float((cfg.get("gemini_rpm") or {}).get(role, _RPM_DEFAULT.get(role, 8)))
    _rpm[role] = rpm
    gap = 60.0 / max(rpm, 0.1)
    wait = _last_call.get(role, 0) + gap - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    _last_call[role] = time.monotonic()


def quota_info(e: Exception) -> dict:
    """What a 429 says: which quota (per minute / per day / tokens), and how long to wait."""
    msg = str(e)
    det = json.dumps(getattr(e, "details", None) or {}, default=str) + msg
    ids = re.findall(r"quotaId['\"]?\s*[:=]\s*['\"]([\w-]+)", det)
    delay = re.search(r"retryDelay['\"]?\s*[:=]\s*['\"]?([\d.]+)s", det) or re.search(r"retry in ([\d.]+)\s*s", det, re.I)
    return {"quota": bool(re.search(r"429|RESOURCE_EXHAUSTED", msg)),
            "per_day": any("PerDay" in q for q in ids),
            "zero": bool(re.search(r"limit: ?0\b", det)),
            "delay": float(delay.group(1)) if delay else None, "ids": ids}


def _retry(fn, role: str = "text", tries: int = 8):
    for i in range(tries):
        _pace(role)
        try:
            return fn()
        except Exception as e:
            msg = str(e)
            q = quota_info(e)
            if q["zero"]:  # this model isn't in your plan at all: retrying won't help
                raise
            if q["per_day"]:
                raise DailyQuota(f"AI Studio daily quota used up for {role} ({', '.join(q['ids'])}); it resets at "
                                 f"midnight Pacific time (1:30 pm India time). {msg[:200]}") from e
            if i == tries - 1 or not (q["quota"] or re.search(r"500|502|503|504|UNAVAILABLE|deadline", msg, re.I)):
                raise
            if q["quota"]:  # per-minute limit: wait as long as Google asks, and slow this role down
                _rpm[role] = max(0.5, _rpm.get(role, 4) * 0.7)
                wait = min(max(q["delay"] or 30.0, 5.0) + 2, 120)
            else:
                wait = min(2 ** i * 5, 60)
            print(f"  gemini {role}: {'rate limit' if q['quota'] else msg[:80]} -> waiting {wait:.0f}s"
                  + (f" (now {_rpm[role]:.1f} requests/min)" if q["quota"] else ""))
            time.sleep(wait)


def _generate(role: str, contents, conf):
    """generate_content on the model for this role; if Google says that model is gone
    (404 / no longer available), move on to the next newest suitable model."""
    tried = []
    while True:
        name = model(role)
        try:
            return _retry(lambda: client().models.generate_content(model=name, contents=contents, config=conf), role)
        except Exception as e:
            gone = re.search(r"404|NOT_FOUND|no longer available|not supported for generateContent", str(e))
            # each model has its own quota: text/images may move to another model, but the voice
            # must not change model mid-video, so TTS quota errors go up to the caller
            quota = isinstance(e, DailyQuota) or quota_info(e)["zero"]
            if role == "tts" and not gone:
                raise
            if not (gone or quota):
                raise
            tried.append(name)
            try:
                other = {"text": ["text_fast"], "text_fast": ["text"]}.get(role, [])
                nxt = [n for r in [role, *other] for n in models_for(r) if n not in tried]
            except Exception:
                nxt = []
            if not nxt or len(tried) >= 6:
                raise
            print(f"  model {name} unavailable ({str(e)[:160]}); trying {nxt[0]}")
            _model_choice[role] = nxt[0]


def text(prompt, system: str | None = None, fast=False, temperature=0.9, images: list[tuple[bytes, str]] | None = None) -> str:
    from google.genai import types
    contents = [types.Part.from_bytes(data=b, mime_type=m) for b, m in (images or [])] + [prompt]
    conf = types.GenerateContentConfig(system_instruction=system, temperature=temperature)
    return _generate("text_fast" if fast else "text", contents, conf).text


def json_call(prompt, system: str | None = None, fast=False, temperature=0.9, images=None):
    """Ask for JSON and parse it (tolerates ```json fences)."""
    from google.genai import types
    contents = [types.Part.from_bytes(data=b, mime_type=m) for b, m in (images or [])] + [prompt]
    conf = types.GenerateContentConfig(system_instruction=system, temperature=temperature, response_mime_type="application/json")
    last = None
    for attempt in range(4):  # models sometimes return slightly broken JSON: repair, else ask again
        raw = _generate("text_fast" if fast else "text", contents, conf).text or ""
        raw = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
        for cand in (raw, re.sub(r",\s*([}\]])", r"\1", raw)):  # second try: drop trailing commas
            try:
                return json.loads(cand)
            except json.JSONDecodeError as e:
                last = e
        print(f"  gemini returned invalid JSON ({last}); asking again ({attempt + 1}/3)")
        conf = types.GenerateContentConfig(system_instruction=system, temperature=max(0.2, temperature - 0.3),
                                           response_mime_type="application/json")
    raise last


def tts_models() -> list[str]:
    """Speech models this API key can use, newest first (as listed by AI Studio)."""
    return models_for("tts")


def _tts_model() -> str:
    return model("tts")


def speech(text_: str, voice: str | None = None, style: str | None = None) -> tuple[bytes, str]:
    """Narration via Google AI Studio (Gemini TTS). Returns (audio bytes, mime type);
    the mime type is usually raw PCM, e.g. "audio/L16;codec=pcm;rate=24000"."""
    from google.genai import types
    voice = voice or cfg["models"]["voice"]
    style = style or cfg["models"].get("voice_style", "")
    prompt = f"{style.strip()}\n\nRead this:\n{text_}" if style else text_
    conf = types.GenerateContentConfig(
        response_modalities=["AUDIO"],
        speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(
            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice))),
    )
    for attempt in range(3):  # TTS now and then returns an empty answer: ask again
        r = _generate("tts", prompt, conf)
        cand = (r.candidates or [None])[0]
        parts = (cand.content.parts if cand and cand.content else None) or []
        part = next((p.inline_data for p in parts if getattr(p, "inline_data", None) and p.inline_data.data), None)
        if part:
            return part.data, (part.mime_type or "audio/L16;rate=24000")
        print(f"  tts returned no audio (finish: {getattr(cand, 'finish_reason', None)}); retrying")
    raise RuntimeError("Gemini TTS returned no audio for this line 3 times")


def speech_to_wav(text_: str, dest, voice: str | None = None, style: str | None = None):
    import wave
    data, mime = speech(text_, voice, style)
    if "wav" in mime.lower():
        open(dest, "wb").write(data)
        return dest
    m = re.search(r"rate=(\d+)", mime)
    with wave.open(str(dest), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(int(m.group(1)) if m else 24000); w.writeframes(data)
    return dest


def image(prompt: str, aspect: str = "16:9") -> bytes:
    """Generate one image, returns PNG/JPEG bytes."""
    from google.genai import types
    conf = types.GenerateContentConfig(response_modalities=["IMAGE"], image_config=types.ImageConfig(aspect_ratio=aspect))
    r = _generate("image", prompt, conf)
    for part in r.candidates[0].content.parts:
        if getattr(part, "inline_data", None) and part.inline_data.data:
            return part.inline_data.data
    raise RuntimeError("image model returned no image")
