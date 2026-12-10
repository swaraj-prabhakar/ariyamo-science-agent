"""Loads config.yaml + .env. Everything tunable lives in config.yaml."""
from __future__ import annotations

import json
import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

cfg: dict = yaml.safe_load((ROOT / "config.yaml").read_text())
DATA = ROOT / "data"
OUT = ROOT / "output"
DATA.mkdir(exist_ok=True)
OUT.mkdir(exist_ok=True)

FONT_DISPLAY = str(ROOT / "assets/fonts/Anton-Regular.ttf")
FONT_BOLD = str(ROOT / "assets/fonts/Inter-ExtraBold.ttf")
FONT_BODY = str(ROOT / "assets/fonts/Inter-Medium.ttf")


def profile() -> dict:
    """The channel style profile: data/channel_profile.json (written by `analyze`),
    falling back to the bundled default."""
    p = DATA / "channel_profile.json"
    if not p.exists():
        p = ROOT / "agent/default_profile.json"
    return json.loads(p.read_text())


def gemini_key() -> str | None:
    return os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
