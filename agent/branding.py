"""Channel branding kit: logo, banner (with YouTube safe area), watermark,
channel description/keywords/tagline and a trailer script."""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import llm
from .config import FONT_BOLD, FONT_DISPLAY, OUT, cfg, profile
from .render import still


def _text_center(im, text, font, y, fill="#fff", glow=None, stroke=0):
    d = ImageDraw.Draw(im)
    w = d.textlength(text, font=font)
    x = (im.width - w) / 2
    if glow:
        g = Image.new("RGBA", im.size)
        ImageDraw.Draw(g).text((x, y), text, font=font, fill=glow)
        im.alpha_composite(g.filter(ImageFilter.GaussianBlur(font.size // 6)))
        d = ImageDraw.Draw(im)
    d.text((x, y), text, font=font, fill=fill, stroke_width=stroke, stroke_fill="#000")


def run() -> Path:
    out = OUT / "branding"
    out.mkdir(parents=True, exist_ok=True)
    p = profile()
    name = cfg["channel"]["name"]
    acc = p.get("brand", {}).get("accent", "#3ee0ff")

    # copy
    if llm.offline():
        copy = {"tagline": "The science they never told you.", "description": p["niche"], "keywords": "science space physics biology mysteries",
                "trailer_script": "", "about_links": []}
    else:
        copy = llm.json_call(f"""Write YouTube channel branding copy for "{name}".
Profile: {json.dumps({k: p[k] for k in ('niche', 'audience', 'content_pillars', 'tone')})}
Return JSON: {{"tagline": "<= 6 words", "description": "channel About text, 600-900 chars, keyword-rich first 150 chars, upload schedule, no emojis spam",
"keywords": "space-separated channel keywords, multi-word ones in quotes",
"trailer_script": "45-second channel trailer narration with a hook, what viewers get, and a subscribe reason",
"playlist_names": ["5 playlists grouping the content pillars"]}}""", fast=True)
    (out / "copy.json").write_text(json.dumps(copy, indent=2))

    # logo: glowing atom, monogram
    still({"type": "atom", "params": {"shells": 3}, "duration": 6, "seed": 5, "accent": acc, "bloom": 1.1}, out / "logo_bg.png", 800, 800, t=3)
    logo = Image.open(out / "logo_bg.png").convert("RGBA")
    mono = "".join(w[0] for w in name.split()[:3]).upper()
    _text_center(logo, mono, ImageFont.truetype(FONT_DISPLAY, 250), 235, glow=acc, stroke=6)
    mask = Image.new("L", logo.size)
    ImageDraw.Draw(mask).ellipse((0, 0, 800, 800), fill=255)
    logo.putalpha(mask)
    logo.save(out / "logo.png")

    # banner 2560x1440, everything important inside the 1546x423 safe area
    still({"type": "galaxy", "params": {}, "camera": "static", "duration": 6, "seed": 9, "accent": acc}, out / "banner_bg.png", 2560, 1440, t=3)
    b = Image.open(out / "banner_bg.png").convert("RGBA")
    shade = Image.new("RGBA", b.size, (0, 0, 0, 0))
    ImageDraw.Draw(shade).rectangle((0, 1440 // 2 - 260, 2560, 1440 // 2 + 260), fill=(0, 0, 0, 120))
    b.alpha_composite(shade.filter(ImageFilter.GaussianBlur(60)))
    _text_center(b, name.upper(), ImageFont.truetype(FONT_DISPLAY, 190), 1440 // 2 - 150, glow=acc, stroke=4)
    _text_center(b, copy["tagline"].upper(), ImageFont.truetype(FONT_BOLD, 54), 1440 // 2 + 80, fill=acc)
    sched = f"NEW VIDEOS EVERY WEEK  ·  DAILY SHORTS"
    _text_center(b, sched, ImageFont.truetype(FONT_BOLD, 34), 1440 // 2 + 160, fill="#ffffffcc")
    b.convert("RGB").save(out / "banner.png")

    # watermark (video branding) 150x150
    wm = logo.resize((150, 150), Image.LANCZOS)
    wm.save(out / "watermark.png")
    print(f"  branding kit in {out}")
    return out
