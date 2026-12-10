# Untold Science Lab: YouTube channel agent

An autonomous production agent for a faceless, cinematic science channel. It studies the
channel, picks topics, writes retention-optimised scripts, fact-checks them, narrates with
Gemini TTS, renders original 3D visuals with three.js (and optionally headless Blender),
scores music, mixes, captions, makes thumbnails and branding, and uploads everything on a
schedule at the best publish times.

```
analyze ─► channel_profile.json ─┐
                                 ▼
ideas (Gemini + Google Search) ─► script + shot list (Gemini) ─► fact-check pass
                                 │
        ┌────────────────────────┼──────────────────────────┬────────────────────┐
        ▼                        ▼                          ▼                    ▼
 narration per scene      3D shots (three.js in       AI stills for "image"   music bed (Lyria
 (Gemini TTS)             headless Chromium, or       shots (Gemini image)    RealTime / own
        │                 Blender hero shots)                                  tracks / procedural)
        └──────────────► ffmpeg: cut to voice, whooshes on chapter changes, ducking, -14 LUFS
                                 │
             captions (SRT upload / burned karaoke for Shorts) · 3 thumbnail variants
             title options · description with chapters + sources · tags · comment
                                 │
              approval gate ─► scheduler (best slot) ─► YouTube upload with publishAt
                                 │
              maintain: engagement comment after publish, analytics ─► monthly re-analysis
```

## What "cloning the channel" means here

`python -m agent analyze` pulls every upload of `@untoldsciencelab` (titles, durations,
views, publish times), reads the opening lines of the top videos' transcripts, shows the top
thumbnails to Gemini, and writes `data/channel_profile.json` plus a readable
`data/analysis_report.md`. That profile drives everything: niche, content pillars,
narration tone, hook and title formulas, long/short target lengths, thumbnail rules, brand
colours, cadence and which publish days and hours have done best.

The agent learns the channel's formulas but writes **original** scripts and visuals. It
never reuses the channel's own scripts, footage or titles. Until you run `analyze`, a starter
profile inferred from the channel name is used (`agent/default_profile.json`).

## Setup

```bash
git clone <this repo> yt-agent && cd yt-agent
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium     # or set CHROMIUM_PATH to an existing Chrome
npm ci                                    # three.js + fonts for the renderer
sudo apt install ffmpeg                   # brew install ffmpeg on macOS
cp .env.example .env                      # fill in the keys below
```

1. **Gemini key** (Google AI Studio, https://aistudio.google.com/apikey) → `GEMINI_API_KEY`.
   Check the model names in `config.yaml` → `models:` against AI Studio, since they change often.
2. **YouTube Data API key** (Google Cloud Console → enable *YouTube Data API v3* and
   *YouTube Analytics API* → Credentials → API key) → `YOUTUBE_API_KEY`.
3. **OAuth client for uploading**: same project → Credentials → OAuth client ID → *Desktop app*.
   Download it as `secrets/client_secret.json`, add your Google account as a test user
   on the OAuth consent screen, then run `python -m agent auth` once (opens a browser).

## Daily use

```bash
python -m agent analyze                 # learn the channel (re-run monthly; autopilot does it)
python -m agent branding                # logo, banner, watermark, About text -> output/branding
python -m agent branding --upload       # push banner + About text to the channel
python -m agent ideas                   # see the topic shortlist
python -m agent make long               # one long video + 3 spin-off Shorts
python -m agent make short --topic "Why octopuses have three hearts"
python -m agent queue                   # everything made, with status and slot
python -m agent approve <id> | --all    # approve after watching output/<id>/final.mp4
python -m agent slots --kind long       # next best publish times
python -m agent autopilot --days 7      # fill the week: make, schedule, upload approved
python -m agent maintain                # post engagement comments, pull analytics
```

Each video folder `output/<id>/` holds `final.mp4`, `thumb_a/b/c.jpg`, `captions.srt`,
`script.json` (with `factcheck_notes`), and `meta.json` (title options, description, tags).

### Running it hands-off

`autopilot` is idempotent. Run it daily with cron (`deploy/crontab.txt`), a systemd timer
(`deploy/yt-agent.timer`) or GitHub Actions (`.github/workflows/autopilot.yml`). With
`publishing.require_approval: true` (default) it renders and schedules, then waits for
`approve`. Set it to `false` for fully automatic posting.

Uploads go up as **private with `publishAt`**, and YouTube makes them public at the chosen
slot. Longs are scheduled before their Shorts, and each Short's description links to the
full video.

## How the content is built to retain viewers

- **Hook first.** Scene 1 is the most shocking line on the strongest visual. No intro, no
  "hi guys". Shorts get an on-screen hook label in the first second.
- **Open loops and re-hooks** every 60–90 s, plus chapter cards phrased as questions.
- **Pattern interrupts.** Every scene changes visual type or camera. Long-video shots run
  6–12 s and Shorts shots 2–4 s. The camera always moves (dolly, orbit, drift, rise).
- **Concrete scale.** Count-up numbers ("13.8 BILLION"), size comparisons and timelines.
- **Shorts loop.** The last line flows back into the first, and word-by-word captions keep
  the eye moving.
- **Long-video ending.** A teaser into another video over a 20 s end-screen backdrop.
- **Accuracy.** A separate strict fact-check pass fixes errors and checks that the video
  delivers what its title and thumbnail promise.

## Visual library (`renderer/scenes.js`)

planet (earth/rocky/gas/lava/ice/mars, rings, atmosphere), star, black hole (accretion disk +
lensed halo), spiral galaxy (90k particles), warp starfield, atom, DNA, neural network with
pulses, wave interference, cells/microbes, scale comparison, timeline, big-number/chapter
cards, and AI-generated stills animated as 2.5D. All shots get bloom, ACES tone mapping,
vignette and film grain. Shots are deterministic functions of time, so renders are
reproducible and run in parallel across CPU cores. Add a scene type by writing one
`S.name = (ctx, P) => update(t)` function and listing it in `scriptwriter.VISUALS`.

**Blender (optional):** if `blender` is on PATH, scripts may request one photoreal `blender`
hero shot per video (`agent/blender.py`, Eevee). If Blender isn't available, that shot falls
back to three.js.

**Render speed:** about 0.65 s per 1080p frame on a 4-core CPU (software WebGL), so a
9-minute video takes roughly an hour. On a machine with a GPU, set
`render.chromium_args: ["--use-angle=vulkan", "--enable-gpu"]` (or `--use-angle=metal` on
macOS) for a large speed-up. On CPU only, `render.scale: 0.67` renders at 720p and upscales.

## Things YouTube only allows in Studio (not in the API)

- **API audit.** Videos uploaded by an *unverified* API project are locked to private. Submit
  the project for the YouTube API compliance audit (Google Cloud → YouTube Data API →
  quotas → audit form) before relying on automatic publishing. The default quota also
  limits how many uploads per day the project can make.
- **Custom thumbnails** need a phone-verified channel.
- **End screens, cards, pinning a comment, the profile picture, the watermark and
  Test & Compare** are set in Studio. The agent produces the assets for each (end-screen
  backdrop, logo, watermark, thumbnail variants B and C).
- **Disclosure.** Uploads set `containsSyntheticMedia: true` (AI voice and imagery). Keep it on.
- **Monetisation.** YouTube's policy on mass-produced, repetitive ("inauthentic") content
  applies to automated channels. Keep the approval gate on, vary formats, and add your own
  edits or commentary where you can.

## Files

```
agent/analyze.py      channel study -> style profile        agent/scheduler.py  best publish slots
agent/ideas.py        topic brainstorm + scoring            agent/youtube.py    Data/Analytics API, OAuth
agent/scriptwriter.py script, shot list, metadata, fact-check  agent/pipeline.py produce / upload / maintain
agent/audio.py        TTS, Lyria/procedural music, mix      agent/branding.py   logo, banner, watermark, copy
agent/render.py       Playwright -> ffmpeg shot renderer    agent/thumbnail.py  3 thumbnail variants
agent/captions.py     SRT + karaoke ASS                     agent/blender.py    optional Blender hero shot
renderer/             three.js scene library + overlays     config.yaml         every tunable setting
```

Test the pipeline without any API keys: `AGENT_OFFLINE=1 python -m agent make short`. This uses
a built-in demo script and silent narration, with everything else real.
