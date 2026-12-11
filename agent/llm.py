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
        _client = genai.Client(api_key=key)
    return _client


def _retry(fn, tries=5):
    for i in range(tries):
        try:
            return fn()
        except Exception as e:  # rate limits / transient 5xx
            msg = str(e)
            if i == tries - 1 or not re.search(r"429|500|502|503|504|RESOURCE_EXHAUSTED|UNAVAILABLE|deadline", msg, re.I):
                raise
            wait = 2 ** i * 5
            print(f"  gemini: {msg[:120]} -> retry in {wait}s")
            time.sleep(wait)


def text(prompt, system: str | None = None, fast=False, temperature=0.9, images: list[tuple[bytes, str]] | None = None) -> str:
    from google.genai import types
    model = cfg["models"]["text_fast" if fast else "text"]
    contents = [types.Part.from_bytes(data=b, mime_type=m) for b, m in (images or [])] + [prompt]
    conf = types.GenerateContentConfig(system_instruction=system, temperature=temperature)
    return _retry(lambda: client().models.generate_content(model=model, contents=contents, config=conf)).text


def json_call(prompt, system: str | None = None, fast=False, temperature=0.9, images=None):
    """Ask for JSON and parse it (tolerates ```json fences)."""
    from google.genai import types
    model = cfg["models"]["text_fast" if fast else "text"]
    contents = [types.Part.from_bytes(data=b, mime_type=m) for b, m in (images or [])] + [prompt]
    conf = types.GenerateContentConfig(system_instruction=system, temperature=temperature, response_mime_type="application/json")
    raw = _retry(lambda: client().models.generate_content(model=model, contents=contents, config=conf)).text
    raw = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
    return json.loads(raw)


_tts_choice = None


def tts_models() -> list[str]:
    """Speech models this API key can use, newest first (as listed by AI Studio)."""
    names = [m.name.split("/")[-1] for m in client().models.list() if "tts" in m.name.lower()]
    def rank(n):  # prefer newer versions, then flash over flash-lite, stable over preview
        ver = [int(x) if x.isdigit() else 0 for x in re.findall(r"\d+", n)[:2]]
        return (ver, "lite" not in n, "preview" not in n)
    return sorted(set(names), key=rank, reverse=True)


def _tts_model() -> str:
    """The configured model if it exists, else the newest TTS model AI Studio offers."""
    global _tts_choice
    if _tts_choice:
        return _tts_choice
    want = cfg["models"]["tts"]
    try:
        avail = tts_models()
    except Exception:
        avail = []
    _tts_choice = want if (not avail or want in avail) else avail[0]
    if _tts_choice != want:
        print(f"  tts model {want} not available; using {_tts_choice}")
    return _tts_choice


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
    r = _retry(lambda: client().models.generate_content(model=_tts_model(), contents=prompt, config=conf))
    part = r.candidates[0].content.parts[0].inline_data
    return part.data, (part.mime_type or "audio/L16;rate=24000")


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
    r = _retry(lambda: client().models.generate_content(model=cfg["models"]["image"], contents=prompt, config=conf))
    for part in r.candidates[0].content.parts:
        if getattr(part, "inline_data", None) and part.inline_data.data:
            return part.inline_data.data
    raise RuntimeError("image model returned no image")
