"""Thumbnails: Gemini image (or a 3D still) + huge condensed text, in 3 variants
for YouTube's Test & Compare. Rules come from the channel profile."""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from . import llm
from .config import FONT_DISPLAY, profile
from .render import still

W, H = 1280, 720


def _bg_from_ai(prompt: str, dest: Path, aspect="16:9") -> Path | None:
    if llm.offline():
        return None
    try:
        p = profile()["thumbnail_rules"]
        img = llm.image(f"{prompt}. YouTube thumbnail background art. {p['style']} {p['composition']} "
                        "Leave the left third darker and uncluttered for text. Absolutely no text, letters or logos.", aspect)
        Image.open(io.BytesIO(img)).convert("RGB").save(dest)
        return dest
    except Exception as e:
        print(f"  thumbnail art via Gemini failed ({str(e)[:80]}); using 3D still")
        return None


def _fit(draw, words, font_path, box_w, max_size):
    size = max_size
    while size > 40:
        f = ImageFont.truetype(font_path, size)
        if all(draw.textlength(w, font=f) <= box_w for w in words):
            return f
        size -= 6
    return ImageFont.truetype(font_path, size)


def compose(bg: Path, text: str, accent_word: str, dest: Path, layout="left", accent="#3ee0ff", size=(W, H)):
    w, h = size
    im = Image.open(bg).convert("RGB")
    s = max(w / im.width, h / im.height)
    im = im.resize((int(im.width * s) + 1, int(im.height * s) + 1), Image.LANCZOS)
    im = im.crop(((im.width - w) // 2, (im.height - h) // 2, (im.width - w) // 2 + w, (im.height - h) // 2 + h))
    im = ImageEnhance.Contrast(ImageEnhance.Color(im).enhance(1.25)).enhance(1.15)
    # darken the text side so the words pop
    shade = Image.new("L", (w, h))
    sd = ImageDraw.Draw(shade)
    for x in range(w):
        k = (1 - x / (w * 0.65)) if layout == "left" else (x / w - 0.35) / 0.65 if layout == "right" else 0
        sd.line([(x, 0), (x, h)], fill=int(max(0, min(1, k)) * 190))
    if layout == "bottom":
        for y in range(h):
            sd.line([(0, y), (w, y)], fill=int(max(0, (y / h - .45) / .55) * 210))
    im = Image.composite(Image.new("RGB", (w, h), (0, 0, 0)), im, shade)

    words = text.upper().split()
    lines = [" ".join(words)] if layout == "bottom" else ([" ".join(words[:2]), " ".join(words[2:])] if len(words) > 2 else words)
    lines = [l for l in lines if l]
    d = ImageDraw.Draw(im)
    box_w = w * (0.9 if layout == "bottom" else 0.5)
    f = _fit(d, lines, FONT_DISPLAY, box_w, int(h * (0.22 if layout == "bottom" else 0.3)))
    lh = int(f.size * 1.02)
    y0 = (h - lh * len(lines)) // 2 if layout != "bottom" else h - lh * len(lines) - int(h * .06)
    acc = accent_word.upper()
    placed = []  # (x, y, word, colour)
    for i, line in enumerate(lines):
        lw = d.textlength(line, font=f)
        x = int(w * .05) if layout == "left" else int(w * .95 - lw) if layout == "right" else int((w - lw) / 2)
        y = y0 + i * lh
        for word in line.split(" "):
            placed.append((x, y, word, accent if acc and acc in word else "#ffffff"))
            x += d.textlength(word + " ", font=f)
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for x, y, word, c in placed:
        gd.text((x, y), word, font=f, fill=c + "b0")
    im = Image.alpha_composite(im.convert("RGBA"), glow.filter(ImageFilter.GaussianBlur(f.size // 7)))
    d = ImageDraw.Draw(im)
    for x, y, word, c in placed:
        d.text((x, y), word, font=f, fill=c, stroke_width=max(4, f.size // 18), stroke_fill="#000000")
    im.convert("RGB").save(dest, quality=92)
    return dest


def make(script: dict, out_dir: Path, vertical=False) -> list[Path]:
    """Return 3 thumbnail variants; [0] is uploaded, the rest are for Test & Compare."""
    th = script["thumbnail"]
    prof = profile()
    accent = prof.get("brand", {}).get("accent", "#3ee0ff")
    size = (1080, 1920) if vertical else (W, H)
    bgs = []
    ai = _bg_from_ai(th.get("image_prompt") or script["titles"][0], out_dir / "thumb_bg_ai.png", "9:16" if vertical else "16:9")
    if ai:
        bgs.append(ai)
    # Claude-written 3D scenes of this video make the most on-topic backgrounds: the hook shot + one from the middle
    custom = [sc["visual"] for sc in script.get("scenes", []) if (sc.get("visual") or {}).get("type") == "custom"]
    picks = [custom[k] for k in sorted({0, len(custom) // 2})] if custom else []
    for j, v in enumerate(picks):
        try:
            bgs.append(still({"type": "custom", "params": v["params"], "duration": 8, "seed": 11 + j, "accent": accent,
                              "fov": 55 if vertical else 45}, out_dir / f"thumb_bg_scene{j}.png", *size, t=5.5))
        except Exception as e:
            print(f"  thumbnail still failed: {str(e)[:80]}")
    sc = th.get("scene") or {"type": "black_hole"}
    if len(bgs) < 2:
        bgs.append(still({"type": sc.get("type"), "params": sc.get("params", {}), "duration": 6, "seed": 11,
                          "accent": accent}, out_dir / "thumb_bg_3d.png", *size, t=4.5))
    layouts = ["bottom"] if vertical else ["left", "right", "bottom"]
    outs = []
    for i in range(3):
        outs.append(compose(bgs[i % len(bgs)], th["text"], th.get("accent_word", ""), out_dir / f"thumb_{'abc'[i]}.jpg",
                            layout=layouts[i % len(layouts)], accent=[accent, "#ffd23f", "#ff3d5a"][i], size=size))
    return outs
