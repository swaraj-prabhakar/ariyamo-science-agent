"""3D visuals written by Claude: one custom three.js scene per narration line.

1. A "visual director" call plans every shot of the video at once (so shots fit the
   line, follow each other, and never repeat).
2. For each shot Claude writes the scene code (the body of a function that builds the
   scene and returns update(t)). The renderer runs it as scene type "custom".
3. Every scene is test-rendered at low resolution; errors, black/flat/frozen frames and
   scenes too slow for the CI machine go back to Claude to fix (up to 2 rounds). A scene
   that still fails keeps the script's built-in visual.

Needs ANTHROPIC_API_KEY. Generated code is cached in output/<video>/scenes/, so a re-run
of the same video costs nothing.
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .config import cfg

_client = None
_lock = threading.Lock()
_test_lock = threading.Lock()  # one test render at a time, so frame timings aren't skewed by each other
_usage = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}

# USD per million tokens (input, output) for the cost line printed after each video
_PRICES = {"claude-opus-5-5": (4, 20), "claude-sonnet-5-5": (2, 10), "claude-haiku-5-5": (0.1, 0.5),
           "claude-fable-5-2": (8, 40)}


def enabled() -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY")) and cfg.get("visuals", {}).get("engine", "claude") == "claude"


def _conf(key, default):
    return cfg.get("visuals", {}).get(key, default)


def client():
    global _client
    if _client is None:
        import anthropic
        _client = anthropic.Anthropic(max_retries=4)  # reads ANTHROPIC_API_KEY
    return _client


def _model():
    return _conf("model", "claude-opus-5-5")


def _call(system: str, messages: list, max_tokens: int = 32000, output_config: dict | None = None):
    """One streamed request with adaptive thinking; refusals fall back server-side."""
    model = _model()
    kw = {}
    if model in ("claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1", "claude-opus-5"):
        kw = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
    oc = {"effort": _conf("effort", "medium"), **(output_config or {})}
    with client().beta.messages.stream(
        model=model, max_tokens=max_tokens,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        thinking={"type": "adaptive"}, output_config=oc, messages=messages, **kw,
    ) as stream:
        msg = stream.get_final_message()
    u = msg.usage
    with _lock:
        _usage["input"] += u.input_tokens or 0
        _usage["output"] += u.output_tokens or 0
        _usage["cache_read"] += getattr(u, "cache_read_input_tokens", 0) or 0
        _usage["cache_write"] += getattr(u, "cache_creation_input_tokens", 0) or 0
    if msg.stop_reason == "refusal":
        raise RuntimeError("Claude declined this scene")
    if msg.stop_reason == "max_tokens":
        raise RuntimeError("scene answer was cut off (max_tokens)")
    return msg


def _text(msg) -> str:
    return "".join(b.text for b in msg.content if b.type == "text")


# ---------------------------------------------------------------- prompts

SCENE_SYSTEM = r"""You are the 3D motion designer of "Ariyamo Science", a Malayalam science and
curiosity YouTube channel (Kerala stories, world wonders, nature, the human body, space, everyday
science). For each narration line you write ONE short three.js scene that shows exactly what the
line is about, so a viewer with the sound off can still follow the story.

# How your code runs
Your code is the BODY of `function (THREE, ctx, P, H) { ... }` and must `return` a function
`update(t)`. Setup runs once; then update(t) is called for every frame (t = seconds from 0 to
ctx.dur) and the canvas is screenshotted. three.js r170 is passed in as THREE (ES module build).
Post-processing is already added for you: ACES tone mapping, UnrealBloom (strength ~0.75,
threshold 0.55), vignette and film grain.

ctx:
  ctx.scene, ctx.camera   THREE.Scene and a PerspectiveCamera (fov 45 for 16:9, 55 for 9:16).
                          Set camera position/lookAt yourself in update(t).
  ctx.W, ctx.H            frame size in px. ctx.camera.aspect < 1 means a vertical Short:
                          frame the subject taller/closer so it fills a 9:16 frame.
  ctx.dur                 shot length in seconds (typically 4-12).
  ctx.rand()              seeded random in [0,1). Use ONLY this, never Math.random().
  ctx.accent, ctx.accent2 brand colours (cyan-ish, amber-ish) as hex strings.
  ctx.tag(text)           creates a small floating DOM label; push {el, obj, off} to ctx.tags
                          to pin it above a 3D object: ctx.tags.push({el: ctx.tag('Kochi'), obj: mesh, off: 1.2})

H (helpers):
  H.ease(x)                       smoothstep 0..1 (clamped)
  H.col('#hex')                   new THREE.Color
  H.glowSprite(color, size)       additive glowing sprite (returns THREE.Sprite, not yet added)
  H.starField(ctx, n, r, size)    adds a star field, returns the THREE.Points
  H.nebula(ctx, hexA, hexB, k)    adds a big soft coloured sky sphere
  H.cameraRig(ctx, kind, baseVec3, targetVec3) -> rig(t)   kind: dolly_in|push_out|orbit|rise|drift|static
  H.NOISE                         GLSL string with hash(vec3), noise(vec3), fbm(vec3) (6 octaves)
  H.mulberry32(seed)              seeded random generator factory

# Hard rules
- Deterministic: everything visible is a pure function of t. No Math.random, Date, performance.now,
  setTimeout, requestAnimationFrame, async code or accumulating state between frames
  (compute positions from t, don't add deltas).
- Self-contained and procedural: no textures, models, fonts or files to load, no fetch/import, no
  network (blocked anyway). Build everything from three.js geometries, BufferGeometry, Points,
  InstancedMesh, materials, ShaderMaterial and CanvasTexture drawn with the 2D canvas API.
- It renders on a CPU (SwiftShader) at about 1440x810: keep it light. At most ~150k triangles,
  ~30k points, 3 lights, no shadow maps, no MSAA render targets, fragment shaders with at most
  5 noise octaves and no full-screen ray-marching loops over 48 steps, no per-frame geometry
  rebuilds (update attributes in place, or move/rotate/scale objects).
- Never use THREE.Geometry, THREE.Face3 or other removed APIs; no 3D text geometry (no fonts).
- Don't touch document, window or the renderer except ctx.tag. Don't add post-processing passes.

# Make it look good
- The subject must be concrete and recognisable: model the actual thing the line talks about from
  primitives (a coconut palm = curved segmented trunk + drooping frond strips; a Chinese fishing
  net = wooden cantilever frame + net mesh lines; a houseboat; a lighthouse; an elephant silhouette;
  a heart; a neuron; a monsoon cloud; a temple gopuram outline...). Stylised is fine, vague is not.
- Cinematic and calm: one clear focal subject, depth (foreground / subject / background layers),
  atmospheric fog or haze where it suits, rich but restrained colour, some glow on the key element.
  Daylight scenes are allowed when the line is about day (bright sky gradients, sunlight), not
  everything is night or space. Avoid blowing out to white: keep emissive colours below ~1.5.
- Always in motion but slow: the camera drifts, orbits, dollies or rises over the whole shot,
  with easing; the subject has life (water ripples, particles drifting, leaves swaying, light
  pulsing). Never a frozen frame.
- Leave room for text: the bottom 22% of the frame carries subtitles, so keep the subject in the
  upper three quarters. If the shot has a "big" or "chapter" overlay keep the centre calm; if it
  has a "label" overlay keep the lower-left calm.
- Real people: never a likeness of a real, identifiable person; stylised anonymous silhouettes only.
  Treat religious and cultural subjects respectfully.

# Answer format
A one-line comment saying what the viewer sees, then the code, in ONE ```js block containing only
the function body. No explanation outside the block.

# Example (night waves with glowing plankton)
```js
// Dark Kerala shore at night: waves roll in and break into blue bioluminescent glow under a low moon.
const aspect = ctx.camera.aspect;
H.nebula(ctx, '#03081a', '#0b1f3a', 0.25);                    // dark night sky
H.starField(ctx, 1500, 300, 1.0);
const moon = H.glowSprite('#cfe3ff', 5); moon.position.set(-18, 10, -60); ctx.scene.add(moon);
const geo = new THREE.PlaneGeometry(140, 70, 220, 110); geo.rotateX(-Math.PI / 2); geo.translate(0, 0, -20);
const mat = new THREE.ShaderMaterial({
  uniforms: { t: { value: 0 }, glow: { value: H.col('#2fd9ff') } },
  vertexShader: `uniform float t; varying float vCrest; varying vec3 vP;
    void main(){ vec3 p = position;
      float w = sin(p.z*0.45 - t*1.6)*0.6 + sin(p.x*0.3 + p.z*0.2 - t*1.1)*0.25;
      p.y += w; vCrest = smoothstep(0.55, 0.85, w); vP = p;
      gl_Position = projectionMatrix * modelViewMatrix * vec4(p, 1.0); }`,
  fragmentShader: H.NOISE + `uniform float t; uniform vec3 glow; varying float vCrest; varying vec3 vP;
    void main(){ float n = fbm(vec3(vP.xz*0.6, t*0.3));
      float far = smoothstep(-5.0, -55.0, vP.z);                  // fade the far sea into the night
      vec3 c = mix(vec3(0.004, 0.012, 0.025), vec3(0.01, 0.02, 0.04), far) + glow * vCrest * (0.25 + 0.6*n) * (1.0 - far);
      gl_FragColor = vec4(c, 1.0); }`,
});
const sea = new THREE.Mesh(geo, mat); ctx.scene.add(sea);
const N = 3000, pos = new Float32Array(N * 3), seeds = new Float32Array(N);
for (let i = 0; i < N; i++) { pos.set([(ctx.rand() - .5) * 60, 0, (ctx.rand() - .5) * 40], i * 3); seeds[i] = ctx.rand() * 6.28; }
const pg = new THREE.BufferGeometry(); pg.setAttribute('position', new THREE.BufferAttribute(pos, 3));
const sparks = new THREE.Points(pg, new THREE.PointsMaterial({ color: 0x5ff2ff, size: 0.08, transparent: true, opacity: 0.55, blending: THREE.AdditiveBlending, depthWrite: false }));
ctx.scene.add(sparks);
const base = pos.slice();
const fit = aspect < 1 ? 1.5 : 1;
return (t) => {
  mat.uniforms.t.value = t;
  for (let i = 0; i < N; i++) {
    const x = base[i * 3], z = base[i * 3 + 2];
    pos[i * 3 + 1] = Math.sin(z * 0.45 - t * 1.6) * 0.6 + 0.15 + 0.1 * Math.sin(t * 2 + seeds[i]);
  }
  pg.attributes.position.needsUpdate = true;
  const k = H.ease(t / ctx.dur);
  ctx.camera.position.set(-3 + 6 * k, 3.2 * fit, 16 * fit - 4 * k);
  ctx.camera.lookAt(0, 0.5, -6);
};
```"""


DIRECTOR_SYSTEM = """You are the visual director of "Ariyamo Science", a Malayalam science and curiosity
YouTube channel. Every shot is a procedurally built three.js 3D scene (no photos, no video, no text
rendering), animated over the length of one narration line. You plan the shot list for a whole video
so that each shot clearly shows what its line says, the shots flow as one story, and no two shots look
alike."""


def plan_shots(script: dict, topic: dict, vertical: bool) -> list[dict]:
    scenes = script["scenes"]
    lines = [{"index": i, "chapter": sc.get("chapter"), "line": sc.get("subtitle") or sc.get("narration"),
              "writer_hint": {k: v for k, v in (sc.get("visual") or {}).items() if k in ("type", "params", "camera")},
              "overlay": (sc.get("visual") or {}).get("overlay")} for i, sc in enumerate(scenes)]
    schema = {"type": "object", "additionalProperties": False, "required": ["look", "shots"],
              "properties": {
                  "look": {"type": "string"},
                  "shots": {"type": "array", "items": {
                      "type": "object", "additionalProperties": False,
                      "required": ["index", "subject", "action", "setting", "camera", "palette"],
                      "properties": {"index": {"type": "integer"}, "subject": {"type": "string"},
                                     "action": {"type": "string"}, "setting": {"type": "string"},
                                     "camera": {"type": "string"}, "palette": {"type": "string"}}}}}}
    prompt = f"""Video: {script.get('titles', [topic.get('topic')])[0]}
Topic: {topic.get('topic')}
Format: {'vertical 9:16 YouTube Short' if vertical else '16:9 long video'}

Narration lines (English; the narration itself is Malayalam):
{json.dumps(lines, ensure_ascii=False, indent=1)}

Plan exactly one shot per line, same index order.
- "look": 2-3 sentences of overall visual language for this video (palette family, lighting, mood).
- subject: the concrete thing on screen, named precisely (what a modeller would build).
- action: what moves or changes during the shot.
- setting: where, time of day, weather, background layers.
- camera: one move, e.g. "slow low dolly toward the boat", "high orbit around the island".
- palette: 2-4 colours.
Rules: show what the line literally says (places, animals, objects, processes, numbers as visual
comparisons); the writer_hint is only a suggestion. No two consecutive shots may share subject or
camera move; avoid reusing a subject unless the story returns to it, and then change angle and
setting. Mix scales (wide establishing, medium, macro, cutaway diagram). Everything must be buildable
from simple 3D primitives and shaders; no real person's likeness."""
    msg = _call(DIRECTOR_SYSTEM, [{"role": "user", "content": prompt}], max_tokens=32000,
                output_config={"format": {"type": "json_schema", "schema": schema}})
    data = json.loads(_text(msg))
    by_idx = {s["index"]: s for s in data["shots"]}
    look = data.get("look", "")
    return [{"look": look, **by_idx.get(i, {"subject": lines[i]["line"], "action": "", "setting": "",
                                           "camera": "slow drift", "palette": ""})} for i in range(len(scenes))]


def _scene_prompt(i, sc, plan, plans, vertical, dur):
    ov = (sc.get("visual") or {}).get("overlay")
    prev_ = plans[i - 1] if i else None
    next_ = plans[i + 1] if i + 1 < len(plans) else None
    return f"""Shot {i + 1} of {len(plans)} ({'vertical 9:16 Short' if vertical else '16:9'}), about {dur:.1f} s.
Narration line: "{sc.get('subtitle') or sc.get('narration')}"
Overall look of this video: {plan['look']}
This shot: subject: {plan['subject']}; action: {plan['action']}; setting: {plan['setting']};
camera: {plan['camera']}; palette: {plan['palette']}.
Overlay on this shot: {json.dumps(ov) if ov else 'none'}
Previous shot: {prev_['subject'] + ' / ' + prev_['camera'] if prev_ else 'none (this opens the video: make it striking)'}
Next shot: {next_['subject'] if next_ else 'none'}
Write the scene."""


def _code_of(text: str) -> str | None:
    m = re.findall(r"```(?:js|javascript)?\s*\n(.*?)```", text, re.S)
    return max(m, key=len).strip() if m else None


def _img_block(frame) -> dict:
    buf = io.BytesIO()
    frame.save(buf, format="JPEG", quality=80)
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                        "data": base64.standard_b64encode(buf.getvalue()).decode()}}


def write_scene(i, sc, plans, vertical, dur, spec_base, prod_wh, cache: Path) -> str | None:
    """Ask Claude for one scene, test it, send failures back. Returns working code or None."""
    from .render import test_scene

    if cache.exists():
        return cache.read_text()
    tw, th = (288, 512) if vertical else (512, 288)
    messages = [{"role": "user", "content": _scene_prompt(i, sc, plans[i], plans, vertical, dur)}]
    for attempt in range(1 + _conf("fix_rounds", 2)):
        msg = _call(SCENE_SYSTEM, messages, max_tokens=32000)
        code = _code_of(_text(msg))
        messages.append({"role": "assistant", "content": msg.content})
        if not code:
            messages.append({"role": "user", "content": "Answer with the scene code in one ```js block."})
            continue
        with _test_lock:
            res = test_scene({**spec_base, "type": "custom", "params": {"code": code}, "duration": dur},
                             tw, th, prod_wh[0] * prod_wh[1])
        budget = _conf("max_ms_per_frame", 1500)
        if res["ok"] and res["est_ms"] > budget:
            res["ok"], res["error"] = False, (f"too slow: about {res['est_ms']:.0f} ms per frame at full size on the "
                                              f"render machine (budget {budget} ms). Simplify geometry, particle counts or shaders.")
        if res["ok"]:
            cache.write_text(code)
            return code
        print(f"  scene {i + 1}: test failed ({res['error'][:120]}), asking Claude to fix")
        content = [{"type": "text", "text": f"The test render failed:\n{res['error']}\nFix it and send the full corrected scene."}]
        if res["frames"]:
            content.insert(0, _img_block(res["frames"][-1]))
        messages.append({"role": "user", "content": content})
    return None


def generate(script: dict, topic: dict, durs: list[float], vertical: bool, d: Path, spec_base: dict, prod_wh) -> int:
    """Replace each scene's visual with a Claude-written 3D scene. Returns how many succeeded."""
    from .render import _serve_root

    scenes = script["scenes"]
    cache = d / "scenes"
    cache.mkdir(exist_ok=True)
    plan_file = cache / "plan.json"
    if plan_file.exists():
        plans = json.loads(plan_file.read_text())
    else:
        print(f"  Claude ({_model()}) is planning {len(scenes)} shots")
        plans = plan_shots(script, topic, vertical)
        plan_file.write_text(json.dumps(plans, indent=1, ensure_ascii=False))
    _serve_root()  # start the local file server once, before the worker threads

    def job(i):
        try:
            return i, write_scene(i, scenes[i], plans, vertical, durs[i], spec_base, prod_wh, cache / f"scene_{i:03d}.js")
        except Exception as e:
            print(f"  scene {i + 1}: Claude scene failed: {str(e)[:200]}")
            return i, None

    ok = 0
    with ThreadPoolExecutor(max_workers=_conf("workers", 4)) as ex:
        for i, code in ex.map(job, range(len(scenes))):
            if code:
                v = scenes[i].setdefault("visual", {})
                v["builtin"] = {"type": v.get("type"), "params": v.get("params")}  # kept for reference
                v["type"], v["params"], v["camera"] = "custom", {"code": code}, None
                ok += 1
                print(f"  scene {i + 1}/{len(scenes)}: {plans[i]['subject'][:70]}")
    inp, out = _PRICES.get(_model(), (4, 20))
    cost = (_usage["input"] * inp + _usage["cache_write"] * inp * 1.25 + _usage["cache_read"] * inp * 0.1
            + _usage["output"] * out) / 1e6
    print(f"  Claude scenes: {ok}/{len(scenes)} ok; tokens in {_usage['input'] + _usage['cache_read'] + _usage['cache_write']:,}"
          f" out {_usage['output']:,}; about ${cost:.2f}")
    return ok
