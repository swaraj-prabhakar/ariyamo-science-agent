"""Captions from the script and exact per-scene audio durations.
Word timing inside a scene is spread by syllable-ish length, which is close
enough for display (each scene's start/end is exact)."""
from __future__ import annotations

import re
from pathlib import Path


def words_timed(scenes, durs, pad=0.22):
    out, t = [], 0.0
    for sc, d in zip(scenes, durs):
        ws = sc["narration"].split()
        speak = max(0.3, d - pad)
        weights = [len(re.sub(r"\W", "", w)) + 2 + (4 if w[-1:] in ".,;:?!" else 0) for w in ws]
        tot = sum(weights) or 1
        cur = t
        for w, k in zip(ws, weights):
            dw = speak * k / tot
            out.append((cur, cur + dw, w))
            cur += dw
        t += d
    return out


def _ts(t, srt=True):
    h, m, s = int(t // 3600), int(t % 3600 // 60), t % 60
    return f"{h:02d}:{m:02d}:{s:06.3f}".replace(".", ",") if srt else f"{h}:{m:02d}:{s:05.2f}"


def srt(scenes, durs, dest: Path, max_words=8):
    ws, lines, i = words_timed(scenes, durs), [], 0
    while i < len(ws):
        chunk = ws[i:i + max_words]
        # break early at sentence ends
        for j, (_, _, w) in enumerate(chunk):
            if w[-1] in ".?!" and j >= 2:
                chunk = chunk[:j + 1]
                break
        lines.append((chunk[0][0], chunk[-1][1], " ".join(w for _, _, w in chunk)))
        i += len(chunk)
    dest.write_text("\n".join(f"{n}\n{_ts(a)} --> {_ts(b)}\n{txt}\n" for n, (a, b, txt) in enumerate(lines, 1)))
    return dest


def ass_karaoke(scenes, durs, dest: Path, w: int, h: int, accent="#3ee0ff", per_line=3, font="Anton", size=None):
    """Big centred word-by-word captions (Shorts style); the spoken word is highlighted."""
    size = size or int(h * 0.055)
    a = accent.lstrip("#")
    acc = f"&H00{a[4:6]}{a[2:4]}{a[0:2]}&".upper()
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font},{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,0,0,0,0,100,100,1,0,1,{max(3, size // 12)},{max(2, size // 20)},5,60,60,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ws, ev = words_timed(scenes, durs), []
    ypos = int(h * 0.66)
    for i in range(0, len(ws), per_line):
        chunk = ws[i:i + per_line]
        for j, (a0, a1, _) in enumerate(chunk):
            end = chunk[j + 1][0] if j + 1 < len(chunk) else a1
            txt = " ".join((f"{{\\c{acc}\\fscx110\\fscy110}}{x.upper()}{{\\r}}" if k == j else x.upper())
                           for k, (_, _, x) in enumerate(chunk))
            ev.append(f"Dialogue: 0,{_ts(a0, False)},{_ts(end, False)},Cap,,0,0,0,,{{\\pos({w // 2},{ypos})}}{txt}")
    dest.write_text(head + "\n".join(ev) + "\n")
    return dest
