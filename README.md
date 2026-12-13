# Malayalam science channel agent

An autonomous production agent for your own faceless, cinematic channel of surprising true stories and
facts, from Kerala and around the world, narrated in
**Malayalam** with **English subtitles**. It studies a successful reference channel
(@untoldsciencelab) to learn what works, then makes original videos under your own name and
brand. It picks topics, writes retention-optimised scripts, fact-checks them, narrates in
Malayalam with Gemini TTS, renders original 3D visuals with three.js (and optionally headless
Blender), scores music, mixes, subtitles, makes thumbnails and branding, and uploads everything
on a schedule at the best publish times.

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

## Your channel vs the reference channel

- **Your channel** (`config.yaml` → `channel:`) has its own name, handle, logo, banner, colours,
  tagline and narrator. Run `python -m agent names` for original name ideas. It checks each one
  against the reference and against existing YouTube channels. `branding` refuses to run without
  a name, or with a name that echoes the reference ("Untold …").
- **The reference** (`reference.channels`, default `@untoldsciencelab`; add more if you like) is
  studied only. `python -m agent analyze` pulls its uploads (titles, durations, views), reads the
  opening lines of its top transcripts and looks at its best thumbnails. It writes
  `data/channel_profile.json` with the niche, formats, hook and title formulas, target lengths
  and thumbnail rules. Its name, branding, scripts, titles and thumbnails are never reused, and
  the profile is told to give your channel a different colour palette.

Until you run `analyze`, a starter profile is used (`agent/default_profile.json`).

## What the channel covers

Set the topic mix in `config.yaml` → `content.pillars`; the weight is each topic's share of videos:

| Pillar | Weight |
|---|---|
| Kerala stories and facts: history, places, nature, wildlife, traditions and the science behind them | 3 |
| World mysteries and history | 2 |
| Nature and animals, in Kerala and worldwide | 2 |
| Human body and mind | 1.5 |
| Space and physics | 1.5 |
| Science of everyday life | 1 |

Before each video the agent picks whichever topic is furthest below its share of the last 12
videos, never the same one twice in a row. It then brainstorms topics within it, grounded in
the last month's news through Google Search. Space and science stories mostly use the 3D scenes.
Kerala, history, places and animals mostly use cinematic Gemini images with slow camera moves,
mixed with timelines, number cards and chapter cards. The fact-checker keeps legend separate
from documented fact and checks scripts stay respectful of every community.

## Language: Malayalam narration, English subtitles

Set in `config.yaml` → `channel:` (`language: ml`, `subtitle_language: en`, `metadata_language: en`).

1. The script is written and fact-checked in English, which becomes the subtitle text.
2. Each scene is then rewritten as natural spoken Malayalam (`scriptwriter.localize`). It
   sounds like a Kerala science YouTuber, not a literal translation. Common technical words
   like "black hole" stay in English as people say them, and analogies may be swapped for Kerala
   ones, in which case the English subtitle is updated to match.
3. Google AI Studio's Gemini TTS reads the Malayalam (default `gemini-3.8-flash-tts`, which
   lists Malayalam support). If that model isn't offered to your key, the agent picks the newest
   TTS model AI Studio lists. Run `python -m agent voices` first: it prints the available TTS
   models and saves a Malayalam sample in 8 voices to `output/voices/`. Choose one and set
   `models.voice` in `config.yaml`.
4. English subtitles are timed to each Malayalam line and never run into the next scene.
   Long videos get an uploaded English caption track. Shorts get big burned-in English phrases.
   Uploads are tagged with Malayalam audio and English metadata.
5. On-screen labels, chapter cards and thumbnails are in English.

The schedule uses India time (`Asia/Kolkata`), aimed just before the Kerala/Gulf evening peak.
The reference channel's publish times are ignored because its audience is elsewhere
(`schedule.use_reference_timing`).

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
1. **Claude subscription login**: run `claude setup-token` once → `CLAUDE_CODE_OAUTH_TOKEN`. Claude Code (`claude -p`) plans every
   shot and writes a custom three.js scene for each narration line (`agent/scenegen.py`); each scene is
   test-rendered and sent back to Claude if it errors, is blank, frozen or too slow. Optional: without it
   the built-in scene library is used.
   Check the model names in `config.yaml` → `models:` against AI Studio, since they change often.
2. **YouTube Data API key** (Google Cloud Console → enable *YouTube Data API v3* and
   *YouTube Analytics API* → Credentials → API key) → `YOUTUBE_API_KEY`.
3. **OAuth client for uploading**: same project → Credentials → OAuth client ID → *Desktop app*.
   Download it as `secrets/client_secret.json`, add your Google account as a test user
   on the OAuth consent screen, then run `python -m agent auth` once (opens a browser).

## Daily use

```bash
python -m agent names                   # original name ideas for YOUR channel -> set channel.name
python -m agent analyze                 # study the reference channel (re-run monthly; autopilot does it)
python -m agent branding                # your logo, banner, watermark, About text -> output/branding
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

**GitHub Actions (recommended for this repo):** see [docs/github-actions.md](docs/github-actions.md), or [docs/phone-setup.md](docs/phone-setup.md) to set everything up from a phone.
The workflow is started by your own cron job through the GitHub API. Each run renders, uploads
as private and scheduled, and keeps the agent's memory on a `state` branch. It makes 4 long
videos a week and 2 Shorts a day.

**Your own machine:** run `autopilot` daily with cron (`deploy/crontab.txt`) or a systemd timer
(`deploy/yt-agent.timer`). With `publishing.require_approval: true` (the local default) it
renders and schedules, then waits for `approve`.

Uploads go up as **private with `publishAt`**, and YouTube makes them public at the slot. You
can watch and edit them in the YouTube Studio app before then. Long videos are scheduled before
their Shorts, and each Short's description links to the full video.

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
