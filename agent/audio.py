"""Narration (Gemini TTS), music bed (Lyria RealTime via the Gemini API, or a
procedural ambient fallback / your own tracks in assets/music), whoosh SFX,
ducking and loudness normalisation."""
from __future__ import annotations

import asyncio
import json
import random
import subprocess
import wave
from pathlib import Path

from . import llm
from .config import ROOT, cfg


def _ff(*args):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *map(str, args)], check=True)


def duration(path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
                       capture_output=True, text=True, check=True)
    return float(json.loads(r.stdout)["format"]["duration"])


def _pcm_to_wav(pcm: bytes, path: Path, rate=24000, ch=1):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(ch); w.setsampwidth(2); w.setframerate(rate); w.writeframes(pcm)


def voice_speed() -> float:
    """Narration tempo (config models.voice_speed; 1.25 = 25% faster, pitch unchanged)."""
    return float(cfg["models"].get("voice_speed", 1.0))


def narrate(scenes: list[dict], out_dir: Path, pad: float = 0.22) -> list[float]:
    """One audio file per scene so every shot is cut exactly to its line.
    Returns per-scene durations in seconds (including a short breath pad)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    durs = []
    for i, sc in enumerate(scenes):
        final = out_dir / f"line_{i:03d}.wav"
        if not final.exists():
            raw = out_dir / f"raw_{i:03d}.wav"
            if llm.offline():  # silent placeholder at narration pace
                secs = max(1.2, len((sc.get("subtitle") or sc["narration"]).split()) / 2.6 / voice_speed())
                _ff("-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", f"{secs:.2f}", raw)
            else:
                llm.speech_to_wav(sc["narration"], raw)
            # trim TTS silence at both ends, add a consistent breath at the end
            trim = "" if llm.offline() else ("silenceremove=start_periods=1:start_threshold=-45dB,areverse,"
                                             "silenceremove=start_periods=1:start_threshold=-45dB,areverse,")
            tempo = f"atempo={voice_speed():.3f}," if abs(voice_speed() - 1) > 0.01 and not llm.offline() else ""
            _ff("-i", raw, "-af", f"{trim}{tempo}apad=pad_dur={pad},aresample=48000", "-ac", "1", final)
            raw.unlink(missing_ok=True)
        durs.append(duration(final))
        print(f"  voice {i + 1}/{len(scenes)}  {durs[-1]:.1f}s")
    return durs


def concat_voice(out_dir: Path, n: int, dest: Path):
    lst = out_dir / "voice.txt"
    lst.write_text("".join(f"file '{(out_dir / f'line_{i:03d}.wav').resolve()}'\n" for i in range(n)))
    _ff("-f", "concat", "-safe", "0", "-i", lst, "-c:a", "pcm_s16le", dest)


# ---------------- music ----------------
def music_lyria(prompt: str, seconds: float, dest: Path, bpm: int = 70) -> Path:
    """Generate instrumental music with Lyria RealTime (Gemini API, experimental)."""
    from google import genai
    from google.genai import types

    async def go():
        c = genai.Client(api_key=llm.gemini_key(), http_options={"api_version": "v1alpha"})
        buf = bytearray()
        need = int(seconds * 48000 * 2 * 2)
        async with c.aio.live.music.connect(model="models/lyria-realtime-exp") as s:
            await s.set_weighted_prompts(prompts=[types.WeightedPrompt(text=prompt, weight=1.0)])
            await s.set_music_generation_config(config=types.LiveMusicGenerationConfig(bpm=bpm, temperature=1.0))
            await s.play()
            async for m in s.receive():
                if m.server_content and m.server_content.audio_chunks:
                    buf.extend(m.server_content.audio_chunks[0].data)
                    if len(buf) >= need:
                        break
        return bytes(buf[:need])

    pcm = asyncio.run(go())
    _pcm_to_wav(pcm, dest, rate=48000, ch=2)
    return dest


def music_procedural(seconds: float, dest: Path, seed: int = 0) -> Path:
    """Dark ambient documentary pad: detuned low chord + filtered noise + long echo."""
    rnd = random.Random(seed)
    root = rnd.choice([41.2, 43.65, 46.25, 49.0, 55.0])  # E1..A1
    ratios = [1, 1.5, 2, 2.4, 3, 4.5] if rnd.random() < .5 else [1, 1.498, 2, 2.378, 3, 3.56]
    ins, mix = [], []
    for i, r in enumerate(ratios):
        f = root * r * (1 + rnd.uniform(-.003, .003))
        ins += ["-f", "lavfi", "-i", f"sine=f={f:.2f}:d={seconds:.1f}:r=48000"]
        lfo = rnd.uniform(.03, .15)  # slow swells (tremolo can't go below 0.1 Hz)
        mix.append(f"[{i}]volume='{0.5 / (1 + i * .6):.3f}*(0.7+0.3*sin(2*PI*{lfo:.3f}*t+{rnd.uniform(0, 6):.2f}))':eval=frame[s{i}]")
    k = len(ratios)
    ins += ["-f", "lavfi", "-i", f"anoisesrc=c=pink:r=48000:a=0.08:d={seconds:.1f}"]
    mix.append(f"[{k}]lowpass=f=500,highpass=f=80,volume='0.6+0.4*sin(2*PI*0.04*t)':eval=frame[nz]")
    graph = ";".join(mix) + ";" + "".join(f"[s{i}]" for i in range(k)) + f"[nz]amix=inputs={k + 1}:normalize=0," \
        "lowpass=f=1800,aecho=0.8:0.7:900|1400:0.35|0.25,afade=t=in:d=3," \
        f"afade=t=out:st={max(0, seconds - 4):.1f}:d=4,volume=1.6,aformat=channel_layouts=stereo[out]"
    _ff(*ins, "-filter_complex", graph, "-map", "[out]", "-t", f"{seconds:.1f}", "-ar", "48000", dest)
    return dest


def music_bed(seconds: float, dest: Path, mood: str, seed: int = 0) -> Path:
    tracks = sorted((ROOT / "assets/music").glob("*.[mwo][pag][3vg]"))  # mp3 / wav / ogg
    if tracks:  # your own licensed tracks, looped
        _ff("-stream_loop", "-1", "-i", random.Random(seed).choice(tracks), "-t", f"{seconds:.1f}",
            "-af", f"afade=t=in:d=2,afade=t=out:st={max(0, seconds - 4):.1f}:d=4", "-ar", "48000", "-ac", "2", dest)
        return dest
    if not llm.offline() and cfg["production"].get("lyria_music", True):
        try:
            return music_lyria(f"{mood}, instrumental, cinematic ambient science documentary underscore, no vocals", seconds, dest)
        except Exception as e:
            print(f"  lyria unavailable ({str(e)[:90]}); using procedural pad")
    return music_procedural(seconds, dest, seed)


def whoosh(dest: Path) -> Path:
    _ff("-f", "lavfi", "-i", "anoisesrc=c=white:r=48000:a=0.5:d=1.1", "-af",
        "highpass=f=300,lowpass=f=4000,afade=t=in:d=0.55:curve=exp,afade=t=out:st=0.55:d=0.55,volume=0.5", "-ac", "2", dest)
    return dest


def mix(voice: Path, total: float, music: Path, sfx_times: list[float], dest: Path):
    """Voice + ducked music + whooshes, normalised to the target loudness."""
    wh = whoosh(dest.parent / "whoosh.wav")
    ins = ["-i", voice, "-i", music]
    for _ in sfx_times:
        ins += ["-i", wh]
    mv = cfg["production"].get("music_volume_db", -24)
    g = [f"[0]aresample=48000,aformat=channel_layouts=stereo,apad=whole_dur={total:.2f}[v]",
         "[v]asplit[v1][v2]",
         f"[1]volume={mv + 10}dB[m]",
         "[m][v1]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=400[md]"]
    sx = []
    for i, t in enumerate(sfx_times):
        g.append(f"[{i + 2}]adelay={int(max(0, t - .5) * 1000)}|{int(max(0, t - .5) * 1000)},volume=0.6[x{i}]")
        sx.append(f"[x{i}]")
    g.append(f"[v2][md]{''.join(sx)}amix=inputs={2 + len(sx)}:normalize=0:duration=first,"
             f"loudnorm=I={cfg['production'].get('loudness_lufs', -14)}:TP=-1.5:LRA=11[out]")
    _ff(*ins, "-filter_complex", ";".join(g), "-map", "[out]", "-t", f"{total:.2f}", "-ar", "48000", "-c:a", "pcm_s16le", dest)
