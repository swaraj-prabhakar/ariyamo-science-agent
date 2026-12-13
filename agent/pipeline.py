"""End-to-end production: topic -> script -> voice -> 3D shots -> mix -> captions
-> final MP4 -> thumbnails -> metadata -> (approval) -> scheduled upload."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image

from . import audio, captions, ideas, llm, scheduler, scriptwriter, store, thumbnail, youtube, scenegen
from .config import OUT, ROOT, cfg, profile
from .render import render_shots

ENDSCREEN_SECONDS = 20


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40]


def _fmt(t):
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


def _images(scenes, d: Path, vertical: bool):
    """Generate stills for "image" shots; fall back to an abstract 3D shot if unavailable."""
    for i, sc in enumerate(scenes):
        v = sc["visual"]
        if v.get("type") != "image":
            continue
        dest = d / f"img_{i:03d}.png"
        prompt = v.get("params", {}).get("image_prompt") or v.get("image_prompt") or sc["narration"]
        if not dest.exists() and not llm.offline() and cfg["production"].get("ai_image_scenes", True):
            try:
                img = llm.image(f"Cinematic, photoreal documentary still: {prompt}. Moody dramatic lighting, shallow depth of field. No text.",
                                "9:16" if vertical else "16:9")
                Image.open(io.BytesIO(img)).convert("RGB").save(dest)
            except Exception as e:
                print(f"  image shot {i} failed: {str(e)[:80]}")
        if dest.exists():
            v.setdefault("params", {})["src"] = str(dest)
        else:
            v["type"] = "particles"
            v.setdefault("overlay", None)


def _music_mood(topic: dict, vertical: bool) -> str:
    about = (topic.get("pillar") or "") + " " + topic.get("topic", "")
    space = any(w in about.lower() for w in ("space", "cosmos", "planet", "star", "galaxy", "black hole", "universe"))
    base = "mysterious, awe, deep space ambience" if space else "cinematic documentary underscore, wonder and curiosity, warm"
    return base + (", driving pulse" if vertical else "")


def produce(kind: str = "long", topic: dict | None = None, parent: str | None = None, resume: str | None = None) -> str:
    """Make one video. resume=<id> continues a video paused by AI Studio's daily quota:
    the script, recorded voice lines and Claude scenes already made are reused."""
    if resume:
        row = store.get(resume)
        vid, kind, parent, d = resume, row["kind"], row["parent"], Path(row["dir"])
        topic = json.loads((d / "topic.json").read_text())
        store.update(vid, status="scripted", error=None)
        print(f"[{vid}] resuming: {topic.get('working_title') or topic['topic']}")
    vertical = kind == "short"
    P = cfg["production"][kind]
    W, H = P["width"], P["height"]
    prof = profile()
    brand = prof.get("brand", {})
    if not resume:
        topic = topic or ideas.pick(kind)
        vid = f"{datetime.now():%Y%m%d-%H%M%S}-{kind}-{_slug(topic.get('working_title') or topic['topic'])}"
        d = OUT / vid
        d.mkdir(parents=True)
        (d / "topic.json").write_text(json.dumps(topic, ensure_ascii=False, indent=1))
        store.add(vid, kind, topic["topic"], d, parent=parent, pillar=topic.get("pillar"))
        print(f"[{vid}] {topic.get('working_title') or topic['topic']}")
    try:
        script0 = d / "script0.json"  # the script as written, before visuals are filled in
        if script0.exists():
            script = json.loads(script0.read_text())
        else:
            script = scriptwriter.write_long(topic) if kind == "long" else scriptwriter.write_short(topic)
            script0.write_text(json.dumps(script, indent=2))
        (d / "script.json").write_text(json.dumps(script, indent=2))
        scenes = script["scenes"]
        store.update(vid, title=script["titles"][0])

        (d / "images").mkdir(exist_ok=True)
        use_claude = scenegen.enabled()
        if not use_claude:
            _images(scenes, d / "images", vertical)
        durs = audio.narrate(scenes, d / "voice")
        total_voice = sum(durs)

        seed = int(hashlib.md5(vid.encode()).hexdigest()[:6], 16)
        if use_claude:  # Claude writes a 3D scene for every line; failures keep the built-in visual
            base = {"seed": seed, "accent": brand.get("accent"), "accent2": brand.get("accent2"), "fov": 55 if vertical else 45}
            scenegen.generate(script, topic, durs, vertical, d, base, (W, H))
            (d / "script.json").write_text(json.dumps(script, indent=2))
            _images(scenes, d / "images", vertical)  # only scenes still marked "image"
        specs = []
        for i, (sc, dur) in enumerate(zip(scenes, durs)):
            v = sc["visual"]
            params = dict(v.get("params") or {})
            if v.get("camera"):
                params["camera"] = v["camera"]
            specs.append({"type": v.get("type", "particles"), "params": params, "overlay": v.get("overlay"),
                          "duration": round(dur, 3), "seed": seed + i, "accent": brand.get("accent"), "accent2": brand.get("accent2"),
                          "fov": 55 if vertical else 45})
        if kind == "long":  # end-screen backdrop (add end-screen elements in Studio)
            specs.append({"type": "particles", "params": {}, "duration": ENDSCREEN_SECONDS, "seed": seed,
                          "overlay": {"style": "big", "text": "WATCH NEXT", "sub": cfg["channel"].get("name") or ""}, "accent": brand.get("accent")})
        total = total_voice + (ENDSCREEN_SECONDS if kind == "long" else 0)

        print(f"  rendering {len(specs)} shots, {total:.0f}s at {W}x{H}")
        shots = render_shots(specs, d / "shots", W, H)
        lst = d / "shots.txt"
        lst.write_text("".join(f"file '{s.resolve()}'\n" for s in shots))
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", d / "picture.mp4"], check=True)

        # sound
        audio.concat_voice(d / "voice", len(scenes), d / "voice.wav")
        music = audio.music_bed(total, d / "music.wav", mood=_music_mood(topic, vertical), seed=seed)
        starts, t = [], 0.0
        for sc, du in zip(scenes, durs):
            starts.append(t); t += du
        chapter_starts = [starts[i] for i, sc in enumerate(scenes) if i and sc.get("chapter") != scenes[i - 1].get("chapter")]
        audio.mix(d / "voice.wav", total, music, chapter_starts, d / "mix.wav")

        # captions + final encode
        captions.srt(scenes, durs, d / "captions.srt")
        vf = []
        if P.get("burn_captions"):
            captions.ass_karaoke(scenes, durs, d / "captions.ass", W, H, accent=brand.get("accent", "#3ee0ff"))
            vf = ["-vf", f"subtitles={d / 'captions.ass'}:fontsdir={ROOT / 'assets/fonts'}"]
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", d / "picture.mp4", "-i", d / "mix.wav", *vf,
                        *(["-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p"] if vf else ["-c:v", "copy"]),
                        "-c:a", "aac", "-b:a", "320k", "-shortest", "-movflags", "+faststart", d / "final.mp4"], check=True)

        thumbs = thumbnail.make(script, d, vertical=vertical)

        # metadata
        desc = script["description"].strip()
        if kind == "long":
            ch_names = script.get("chapters") or []
            marks, seen = [], set()
            for i, sc in enumerate(scenes):
                c = sc.get("chapter", 0)
                if c not in seen and c < len(ch_names):
                    seen.add(c); marks.append((starts[i], ch_names[c]))
            if len(marks) >= 3:
                marks[0] = (0, marks[0][1])
                desc += "\n\nChapters\n" + "\n".join(f"{_fmt(a)} {n}" for a, n in marks)
            if script.get("sources"):
                desc += "\n\nSources\n" + "\n".join(f"- {s}" for s in script["sources"])
        else:
            desc += "\n\n{LONG_URL}"
        desc += "\n\n" + " ".join(script.get("hashtags", []))
        meta = {"title": script["titles"][0], "title_options": script["titles"], "description": desc,
                "tags": script.get("tags", []), "pinned_comment": script.get("pinned_comment"),
                "duration": round(total, 1), "thumbnails": [str(t) for t in thumbs], "kind": kind,
                "factcheck_notes": script.get("factcheck_notes", [])}
        (d / "meta.json").write_text(json.dumps(meta, indent=2))
        store.update(vid, status="rendered")
        print(f"  done -> {d / 'final.mp4'} ({total:.0f}s)")

        if kind == "long" and not parent:
            for angle in (script.get("short_angles") or [])[: cfg["production"]["shorts_per_long"]]:
                try:
                    produce("short", {"topic": f"{topic['topic']}: {angle}", "angle": angle, "working_title": angle,
                                      "pillar": topic.get("pillar")}, parent=vid)
                except llm.DailyQuota as e:
                    print(f"  short paused (daily quota): the next run continues it")
                    break
                except Exception as e:
                    print(f"  short failed: {e}")
        return vid
    except llm.DailyQuota as e:
        store.update(vid, status="paused", error=str(e)[:500])
        print(f"  paused: {e}")
        raise
    except Exception as e:
        store.update(vid, status="failed", error=str(e)[:500])
        raise


def assign_slot(vid: str) -> datetime:
    row = store.get(vid)
    start = None
    if row["parent"]:  # spin-off shorts go out after their long video, so they can link to it
        parent = store.get(row["parent"])
        if parent and not parent["publish_at"]:
            assign_slot(parent["id"])
            parent = store.get(parent["id"])
        if parent and parent["publish_at"]:
            start = datetime.fromisoformat(parent["publish_at"]) - timedelta(hours=2)  # earliest = start + 3h
    slot = scheduler.next_slots(row["kind"], 1, start=start)[0]
    store.update(vid, publish_at=slot.isoformat())
    return slot


def upload(vid: str) -> str:
    row = store.get(vid)
    d = Path(row["dir"])
    meta = json.loads((d / "meta.json").read_text())
    if not row["publish_at"]:
        assign_slot(vid)
        row = store.get(vid)
    when = datetime.fromisoformat(row["publish_at"])
    if row["kind"] == "short" and row["parent"]:
        parent = store.get(row["parent"])
        link = f"Full video: https://youtu.be/{parent['youtube_id']}" if parent and parent["youtube_id"] else ""
        meta["description"] = meta["description"].replace("{LONG_URL}", link)
    meta["description"] = meta["description"].replace("{LONG_URL}", "").strip()
    # "scheduled": private + publishAt (YouTube publishes it). "draft": private, no date;
    # review in YouTube Studio and publish/schedule yourself.
    mode = os.getenv("AGENT_PUBLISH_MODE") or cfg["publishing"].get("mode", "scheduled")
    if mode == "draft":
        print(f"[{vid}] uploading as private draft (suggested slot {when:%a %d %b %H:%M %Z})")
        yid = youtube.upload_video(d / "final.mp4", meta, None, privacy="private")
    else:
        print(f"[{vid}] uploading, publishes {when:%a %d %b %H:%M %Z}")
        yid = youtube.upload_video(d / "final.mp4", meta, when)
    store.update(vid, youtube_id=yid, status="uploaded")
    if row["kind"] == "long":
        try:
            youtube.set_thumbnail(yid, Path(meta["thumbnails"][0]))
        except Exception as e:
            print(f"  thumbnail: {e} (custom thumbnails need a phone-verified channel)")
    if row["kind"] == "long":  # shorts have burned-in subtitles; skipping saves API quota
        try:
            youtube.upload_captions(yid, d / "captions.srt", cfg["channel"].get("subtitle_language", "en"))
        except Exception as e:
            print(f"  captions: {e}")
    if cfg["publishing"].get("default_playlist"):
        youtube.add_to_playlist(yid, cfg["publishing"]["default_playlist"])
    print(f"  https://youtu.be/{yid}")
    return yid


def prune_output():
    """CI only: keep just the paused videos' work (script, voice lines, scenes) for the next run."""
    import shutil
    if not OUT.exists():
        return
    for p in OUT.iterdir():
        row = store.get(p.name) if p.is_dir() else None
        if row and row["status"] == "paused":
            for big in ("shots", "picture.mp4", "final.mp4", "mix.wav", "music.wav", "voice.wav"):
                t = p / big
                shutil.rmtree(t, ignore_errors=True) if t.is_dir() else t.unlink(missing_ok=True)
            print(f"  keeping paused work: {p.name}")
        elif p.is_dir():
            shutil.rmtree(p, ignore_errors=True)


def maintain():
    """After publish: post the engagement comment and pull performance metrics."""
    now = datetime.now().astimezone()
    for r in store.list_(status="uploaded"):
        if not r["youtube_id"] or (r["publish_at"] and datetime.fromisoformat(r["publish_at"]) > now):
            continue
        mf = Path(r["dir"]) / "meta.json"
        meta = json.loads(mf.read_text()) if mf.exists() else {}  # CI runs don't keep rendered files
        if not r["commented"] and meta.get("pinned_comment"):
            try:
                youtube.post_comment(r["youtube_id"], meta["pinned_comment"])
                store.update(r["id"], commented=1)
            except Exception as e:
                print(f"  comment {r['youtube_id']}: {e}")
        try:
            perf = youtube.video_performance(r["youtube_id"])
            if perf:
                store.save_metrics(r["youtube_id"], perf)
                print(f"  {r['title'][:50]:50}  {perf}")
        except Exception as e:
            print(f"  metrics: {e}")
