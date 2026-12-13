"""Render three.js shots to MP4 with headless Chromium (Playwright) + ffmpeg.

Every frame is a pure function of t, so renders are deterministic and can be
split across worker processes. Optional Blender hero shots are in blender.py.
"""
from __future__ import annotations

import functools
import http.server
import json
import os
import re
import socketserver
import subprocess
import threading
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from .config import ROOT, cfg

_server = None


def _serve_root() -> int:
    """Serve the project root (renderer/, node_modules/, output/) on localhost."""
    global _server
    if _server:
        return _server.server_address[1]
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a, **k):
            pass

    handler = functools.partial(Quiet, directory=str(ROOT))
    _server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    _server.daemon_threads = True
    threading.Thread(target=_server.serve_forever, daemon=True).start()
    return _server.server_address[1]


def _launch(pw):
    kw = {"args": cfg["render"].get("chromium_args", [])}
    exe = os.getenv("CHROMIUM_PATH") or cfg["render"].get("chromium_path")
    if exe:
        kw["executable_path"] = exe
    return pw.chromium.launch(**kw)


def _url_for(path: str | Path) -> str:
    p = Path(path).resolve()
    return "/" + str(p.relative_to(ROOT)).replace(os.sep, "/")


def render_shot(spec: dict, out: str | Path, width: int, height: int, fps: int) -> Path:
    """Render one shot (spec = {type, params, duration, overlay, ...}) to an mp4."""
    from playwright.sync_api import sync_playwright

    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    spec = dict(spec)
    if spec.get("type") == "image" and spec.get("params", {}).get("src"):
        spec["params"] = {**spec["params"], "src": _url_for(spec["params"]["src"])}
    port = _serve_root()
    n = max(1, round(spec.get("duration", 5) * fps))
    # Render smaller and upscale (big speed-up on CPU-only machines).
    scale = float(os.getenv("AGENT_RENDER_SCALE") or cfg["render"].get("scale", 1.0))
    out_w, out_h = width, height
    width, height = int(width * scale) // 2 * 2, int(height * scale) // 2 * 2
    vf = ["-vf", f"scale={out_w}:{out_h}:flags=lanczos"] if scale != 1.0 else []
    ff = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(fps), "-i", "-", *vf,
         "-c:v", "libx264", "-preset", cfg["render"].get("x264_preset", "medium"), "-crf", str(cfg["render"].get("crf", 18)),
         "-pix_fmt", "yuv420p", "-r", str(fps), str(out)],
        stdin=subprocess.PIPE,
    )
    with sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
        page.goto(f"http://127.0.0.1:{port}/renderer/index.html")
        page.wait_for_function("window.ready === true", timeout=30000)
        page.evaluate("([s,w,h]) => window.setup(s,w,h)", [spec, width, height])
        for i in range(n):
            page.evaluate("t => window.renderAt(t)", i / fps)
            ff.stdin.write(page.screenshot(type="jpeg", quality=93))
        browser.close()
    ff.stdin.close()
    if ff.wait() != 0:
        raise RuntimeError(f"ffmpeg failed for {out}")
    return out


def _job(args):
    spec, out, w, h, fps = args
    if spec.get("type") == "blender":
        from .blender import render_blender_shot
        try:
            return str(render_blender_shot(spec, out, w, h, fps))
        except Exception as e:  # no blender installed, or it failed: fall back to three.js
            print(f"  blender shot failed ({e}); using three.js planet instead")
            spec = {**spec, "type": "planet"}
    if out.exists() and out.with_suffix(".json").exists() and json.loads(out.with_suffix(".json").read_text()) == spec:
        return str(out)  # cached
    render_shot(spec, out, w, h, fps)
    out.with_suffix(".json").write_text(json.dumps(spec))
    return str(out)


def render_shots(specs: list[dict], out_dir: Path, width: int, height: int, fps: int | None = None) -> list[Path]:
    fps = fps or cfg["render"]["fps"]
    jobs = [(s, Path(out_dir) / f"shot_{i:03d}.mp4", width, height, fps) for i, s in enumerate(specs)]
    workers = cfg["render"].get("workers") or max(1, (os.cpu_count() or 2) - 1)
    with ProcessPoolExecutor(max_workers=workers) as ex:
        done = []
        for i, p in enumerate(ex.map(_job, jobs)):
            print(f"  rendered shot {i + 1}/{len(jobs)}  {specs[i].get('type')}")
            done.append(Path(p))
    return done


def still(spec: dict, out: str | Path, width: int, height: int, t: float = 2.0) -> Path:
    """Render a single PNG frame (used for thumbnails and branding)."""
    from playwright.sync_api import sync_playwright

    port = _serve_root()
    spec = dict(spec)
    if spec.get("type") == "image" and spec.get("params", {}).get("src"):
        spec["params"] = {**spec["params"], "src": _url_for(spec["params"]["src"])}
    with sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_page(viewport={"width": width, "height": height})
        page.goto(f"http://127.0.0.1:{port}/renderer/index.html")
        page.wait_for_function("window.ready === true", timeout=30000)
        page.evaluate("([s,w,h]) => window.setup(s,w,h)", [spec, width, height])
        page.evaluate("t => window.renderAt(t)", t)
        page.screenshot(path=str(out), type="png")
        browser.close()
    return Path(out)


def test_scene(spec: dict, width: int, height: int, prod_pixels: int, samples: int = 4) -> dict:
    """Try a shot at low resolution before the real render. Returns
    {ok, error, ms, est_ms, frames: [PIL images]}: catches JS exceptions, shader compile
    errors, blank/black frames, frames that never change, and scenes too slow for CI."""
    import io
    import time
    from PIL import Image, ImageStat
    from playwright.sync_api import sync_playwright

    port = _serve_root()
    spec = {**spec, "strict": True}
    dur = float(spec.get("duration", 6))
    times = [round(dur * f, 3) for f in ([0.02, 0.35, 0.7, 0.97] if samples >= 4 else [0.05, 0.9])]
    res = {"ok": False, "error": None, "ms": 0.0, "est_ms": 0.0, "frames": []}
    logs: list[str] = []
    with sync_playwright() as pw:
        browser = _launch(pw)
        try:
            page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
            page.on("console", lambda m: logs.append(m.text) if m.type in ("error", "warning") else None)
            page.on("pageerror", lambda e: logs.append(f"pageerror: {e}"))
            page.goto(f"http://127.0.0.1:{port}/renderer/index.html")
            page.wait_for_function("window.ready === true", timeout=30000)
            page.evaluate("([s,w,h]) => window.setup(s,w,h)", [spec, width, height])
            page.evaluate("t => window.renderAt(t)", 0.0)  # warm-up: shader compile
            spent = []
            for t in times:
                t0 = time.perf_counter()
                page.evaluate("t => window.renderAt(t)", t)
                shot = page.screenshot(type="jpeg", quality=85)
                spent.append(time.perf_counter() - t0)
                res["frames"].append(Image.open(io.BytesIO(shot)).convert("RGB"))
        except Exception as e:
            res["error"] = str(e).split("Call log:")[0].strip()[:1500]
        finally:
            browser.close()
    bad = [m for m in logs if re.search(r"Shader Error|ERROR:|pageerror|THREE\.WebGL|is not defined|TypeError", m)]
    if not res["error"] and bad:
        res["error"] = "\n".join(bad)[:1500]
    if res["error"]:
        return res
    res["ms"] = 1000 * sum(spent) / len(spent)
    res["est_ms"] = res["ms"] * max(1.0, prod_pixels / (width * height)) ** 0.8
    stats = [ImageStat.Stat(f.convert("L")) for f in res["frames"]]
    if max(s.mean[0] for s in stats) < 6:
        res["error"] = "every test frame is black: the subject is not lit, not in front of the camera, or behind the near/far planes"
    elif max(s.stddev[0] for s in stats) < 3:
        res["error"] = "every test frame is a flat single colour: nothing visible in the shot"
    else:
        from PIL import ImageChops
        diffs = [ImageStat.Stat(ImageChops.difference(a, b).convert("L")).mean[0] for a, b in zip(res["frames"], res["frames"][1:])]
        if max(diffs) < 0.4:
            res["error"] = "the frames do not change over time: animate the camera and/or the subject"
    res["ok"] = res["error"] is None
    return res
