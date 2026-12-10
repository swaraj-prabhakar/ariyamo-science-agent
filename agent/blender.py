"""Optional photoreal hero shot rendered with headless Blender (Eevee).
Used when a script asks for visual type "blender" and `blender` is on PATH;
otherwise the renderer falls back to the three.js planet."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from .config import cfg

BPY = r'''
import bpy, json, math, sys
a = json.loads(sys.argv[sys.argv.index("--") + 1])
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items] else "BLENDER_EEVEE"
sc.render.resolution_x, sc.render.resolution_y = a["w"], a["h"]
sc.render.fps = a["fps"]; sc.frame_start = 1; sc.frame_end = a["frames"]
sc.render.image_settings.file_format = "PNG"; sc.render.filepath = a["out"] + "/f_"
try: sc.eevee.use_bloom = True
except Exception: pass
sc.view_settings.view_transform = "Filmic" if "Filmic" in [i.name for i in bpy.types.ColorManagedViewSettings.bl_rna.properties["view_transform"].enum_items] else "AgX"
w = bpy.data.worlds.new("w"); sc.world = w; w.use_nodes = True
bg = w.node_tree.nodes["Background"]; bg.inputs[0].default_value = (0, 0, 0, 1)
# planet with procedural surface
bpy.ops.mesh.primitive_uv_sphere_add(segments=128, ring_count=96, radius=2)
p = bpy.context.object; bpy.ops.object.shade_smooth()
m = bpy.data.materials.new("planet"); m.use_nodes = True; nt = m.node_tree
bsdf = nt.nodes["Principled BSDF"]
noise = nt.nodes.new("ShaderNodeTexNoise"); noise.inputs["Scale"].default_value = 3.5; noise.inputs["Detail"].default_value = 12
ramp = nt.nodes.new("ShaderNodeValToRGB")
cols = {"earth": [(0.01,0.05,0.2,1),(0.1,0.3,0.1,1)], "mars": [(0.25,0.06,0.02,1),(0.7,0.3,0.12,1)], "ice": [(0.4,0.6,0.8,1),(0.95,0.97,1,1)]}.get(a.get("style"), [(0.1,0.08,0.06,1),(0.6,0.5,0.4,1)])
ramp.color_ramp.elements[0].color = cols[0]; ramp.color_ramp.elements[1].color = cols[1]
nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"]); nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
bump = nt.nodes.new("ShaderNodeBump"); bump.inputs["Strength"].default_value = 0.3
nt.links.new(noise.outputs["Fac"], bump.inputs["Height"]); nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
p.data.materials.append(m)
p.rotation_euler = (0.4, 0, 0)
p.keyframe_insert("rotation_euler", frame=1); p.rotation_euler[2] = 0.6; p.keyframe_insert("rotation_euler", frame=a["frames"])
# atmosphere shell
bpy.ops.mesh.primitive_uv_sphere_add(segments=96, ring_count=64, radius=2.08)
atm = bpy.context.object; bpy.ops.object.shade_smooth()
am = bpy.data.materials.new("atm"); am.use_nodes = True; an = am.node_tree
an.nodes.remove(an.nodes["Principled BSDF"])
lw = an.nodes.new("ShaderNodeLayerWeight"); lw.inputs["Blend"].default_value = 0.35
em = an.nodes.new("ShaderNodeEmission"); em.inputs["Color"].default_value = (0.25, 0.6, 1, 1)
mix = an.nodes.new("ShaderNodeMixShader"); tr = an.nodes.new("ShaderNodeBsdfTransparent")
an.links.new(lw.outputs["Facing"], mix.inputs["Fac"]); an.links.new(tr.outputs[0], mix.inputs[1]); an.links.new(em.outputs[0], mix.inputs[2])
an.links.new(mix.outputs[0], an.nodes["Material Output"].inputs["Surface"])
am.blend_method = "BLEND" if hasattr(am, "blend_method") else None
atm.data.materials.append(am)
# sun + camera dolly
bpy.ops.object.light_add(type="SUN", rotation=(0.3, -1.1, 0)); bpy.context.object.data.energy = 4
bpy.ops.object.camera_add(location=(0, -9, 1.2), rotation=(math.radians(84), 0, 0)); cam = bpy.context.object; sc.camera = cam
cam.keyframe_insert("location", frame=1); cam.location = (0.6, -6.8, 0.9); cam.keyframe_insert("location", frame=a["frames"])
bpy.ops.render.render(animation=True)
'''


def render_blender_shot(spec: dict, out: Path, w: int, h: int, fps: int) -> Path:
    exe = shutil.which(cfg["render"].get("blender_bin", "blender"))
    if not exe:
        raise RuntimeError("blender not installed")
    frames = max(1, round(spec.get("duration", 5) * fps))
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "scene.py"
        script.write_text(BPY)
        args = json.dumps({"w": w, "h": h, "fps": fps, "frames": frames, "out": tmp, "style": spec.get("params", {}).get("style")})
        subprocess.run([exe, "-b", "--factory-startup", "-P", str(script), "--", args], check=True, capture_output=True)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(fps), "-i", f"{tmp}/f_%04d.png",
                        "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", str(out)], check=True)
    return out
