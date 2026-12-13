# Running Ariyamo Science on GitHub Actions

The workflow `.github/workflows/autopilot.yml` runs the agent on GitHub's machines. It has
**no schedule of its own**: your cron job starts it through the GitHub API. Public repos get
standard GitHub-hosted runners (4 CPU cores) free, with no minute limit. Each job may run up
to 6 hours.

Each run:
1. Restores the agent's memory from the `state` branch: what was made, what's scheduled, the
   channel profile.
2. Runs one task. `autopilot` makes what the next 7 days still need (4 long videos a week plus
   2 Shorts a day), renders it, and uploads it to YouTube as private with a scheduled publish time.
3. Saves the memory back to the `state` branch.

Runs never overlap. A second trigger waits for the first to finish.

## One-time setup

### 1. Google Cloud project
1. https://console.cloud.google.com → create a project → **APIs & Services → Library**, and enable
   **YouTube Data API v3** and **YouTube Analytics API**.
2. **Credentials → Create credentials → API key**. This is `YOUTUBE_API_KEY`.
3. **OAuth consent screen**: user type *External*, add your Google account. Then click
   **Publish app** to move it to *In production*.
   **Important:** while the app is in *Testing*, Google expires the login after 7 days and the
   workflow stops uploading. A personal app in production works without Google's verification;
   you'll just see an "unverified app" warning once when you log in.
4. **Credentials → Create credentials → OAuth client ID → Desktop app**. Download the JSON.
5. Apply for the **YouTube API audit** (Google Cloud → YouTube Data API → Quotas → "audit and
   quota extension" form). Until you pass it, YouTube locks videos uploaded through the API to
   private, so scheduled videos won't go public.

### 2. Log in to YouTube once, on your computer
```bash
git clone https://github.com/swaraj-prabhakar/ariyamo-science-agent && cd ariyamo-science-agent
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
mkdir -p secrets && cp ~/Downloads/client_secret_*.json secrets/client_secret.json
python -m agent auth          # browser opens: choose the Ariyamo Science channel
cat secrets/token.json        # copy all of it for the next step
```

### 3. Repository secrets
GitHub repo → **Settings → Secrets and variables → Actions → New repository secret**:

| Name | Value |
|---|---|
| `GEMINI_API_KEY` | from https://aistudio.google.com/apikey |
| `CLAUDE_CODE_OAUTH_TOKEN` | run `claude setup-token` once (Claude subscription login; Claude writes the 3D scenes; optional) |
| `YOUTUBE_API_KEY` | from step 1.2 |
| `YT_TOKEN_JSON` | the whole content of `secrets/token.json` |

Secrets stay hidden even though the repo is public.

### 4. A token for your cron job
GitHub → **Settings → Developer settings → Fine-grained personal access tokens → Generate**:
- Repository access: *Only select repositories* → `ariyamo-science-agent`
- Permissions: **Actions: Read and write**. Nothing else is needed.

Keep it on the machine or service that runs your cron job, never in the repo.

## Triggering a run

```bash
curl -fsS -X POST \
  -H "Authorization: Bearer $GH_PAT" \
  -H "Accept: application/vnd.github+json" \
  https://api.github.com/repos/swaraj-prabhakar/ariyamo-science-agent/actions/workflows/autopilot.yml/dispatches \
  -d '{"ref":"main","inputs":{"task":"autopilot","max_uploads":"4"}}'
```
GitHub answers `204 No Content` when the run has started. Watch it under the repo's **Actions** tab.

Inputs (all optional except `task`):

| Input | Default | Meaning |
|---|---|---|
| `task` | `autopilot` | `autopilot`, `maintain` (comment + analytics), `analyze`, `branding` (uploads banner + About text), `make-long`, `make-short`, `queue` |
| `max_uploads` | `4` | uploads allowed this run; a long video counts 4 (itself + 3 Shorts) |
| `budget_minutes` | `300` | don't start another video after this many minutes |
| `days` | `7` | how far ahead autopilot keeps the calendar full |
| `publish_mode` | `scheduled` | `scheduled`: YouTube publishes at the slot. `draft`: private with no date, and you publish from YouTube Studio |
| `topic` | (empty) | topic for `make-long` / `make-short` |
| `keep_videos` | `no` | `yes` attaches the rendered videos to the run for 5 days. In a public repo anyone can download them, so leave it off |

### Suggested cron jobs (times in IST)
```cron
# every day 01:30: make + upload what's missing (one long video + 3 Shorts per run)
30 1 * * *   curl ... -d '{"ref":"main","inputs":{"task":"autopilot","max_uploads":"4"}}'
# a second daily run for spare Shorts and catching up
30 13 * * *  curl ... -d '{"ref":"main","inputs":{"task":"autopilot","max_uploads":"4"}}'
# every 6 hours: post the engagement comment on newly published videos, pull analytics
15 */6 * * * curl ... -d '{"ref":"main","inputs":{"task":"maintain"}}'
```
Any cron works: a Linux/Mac crontab, a Raspberry Pi, or a free web cron service that can send
a POST with headers.

First run order:
1. `analyze` once, to learn from the reference channel.
2. `branding` once, to upload the banner and About text.
3. Then the daily `autopilot` runs.

## What to expect
- **Time:** one long video (~9 min) with its 3 Shorts takes about 1.5–2 hours on a GitHub
  runner. Two daily runs give 14 runs a week, against the 4 long videos and 14 Shorts a week
  that are needed, so there's plenty of slack for retries.
- **AI Studio (Gemini) rate limits:** the free tier limits requests per minute and per day for
  each model. The agent keeps under the per-minute limits (`gemini_rpm` in `config.yaml`; when
  Google still answers 429 it waits the delay Google gives and slows down), records 8 narration
  lines per voice request (`models.tts_batch_lines`), and when a **daily** limit runs out it pauses
  the video: the script, recorded lines and Claude scenes are kept in the Actions cache and the next
  run (after the reset at midnight Pacific, 1:30 pm IST) continues from there. The run page shows a
  yellow "AI Studio daily quota" note when that happens. With billing on, raise `gemini_rpm`.
- **YouTube API quota:** the default project quota is 10,000 units a day. Historically an upload
  cost about 1,600 units, so 4 uploads ≈ 6,400. Check *Google Cloud → YouTube Data API → Quotas*
  for your current numbers. If you hit the limit, lower `max_uploads` or request more quota.
  Shorts don't upload a caption file (their subtitles are burned in), which saves quota.
- **Timetable (IST):** long videos Mon, Wed and Fri at 18:00 and Sun at 11:00. Shorts at 13:00 and
  20:00 daily. Each spin-off Short goes out after its long video. Edit `schedule:` in
  `config.yaml` to change this.
- **Public repo visibility:** run logs and the `state` branch are public, so upcoming video titles
  and topics are visible to anyone who looks before they publish. The videos themselves stay
  private on YouTube until their publish time.

## Troubleshooting
- **`Not authorised`, or `invalid_grant` in the logs:** the YouTube login expired. Check the
  OAuth app is *In production* (step 1.3), run `python -m agent auth` again locally, and update
  the `YT_TOKEN_JSON` secret.
- **`render files missing`:** a run was cancelled between rendering and uploading. That video is
  marked failed and the next run makes a replacement.
- **Videos stay private after their publish time:** the API audit (step 1.5) hasn't been
  approved yet.
