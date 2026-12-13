# Setting up Ariyamo Science from a phone

No laptop needed. Everything happens in your phone's browser (Chrome or Safari) and the YouTube
app. For the Google Cloud and GitHub settings pages, switch the browser to **Desktop site**
(Chrome: ⋮ menu → Desktop site) so every button shows. Keep a notes app open to paste values into.

Total time: about 45 minutes.

## 1. Create the YouTube channel (5 min)
YouTube app → your profile picture → **Create a channel** (or **Your channel** if you already
have one) → name **Ariyamo Science** → handle **@ariyamoscience**.

## 2. Gemini key from Google AI Studio (2 min)
1. Open **aistudio.google.com/apikey** → sign in → **Create API key**.
2. Copy it into your notes as `GEMINI_API_KEY`.

### 2b. Claude login for the 3D visuals (10 min, once)
Claude writes a custom 3D scene for every line of every video, using **your Claude subscription**
(Pro or Max) through Claude Code, not a paid API key. GitHub needs a long-lived login token for it,
made once with `claude setup-token` in a terminal:

**Android (Termux):**
1. Install **Termux** from F-Droid (the Play Store version is outdated).
2. In Termux, run these one at a time:
   ```
   pkg update -y && pkg install -y nodejs-lts
   npm install -g @anthropic-ai/claude-code
   claude setup-token
   ```
3. It shows a link: open it, sign in to your Claude account, approve, and paste the code back
   into Termux if asked.
4. It prints a token starting with `sk-ant-oat`. Long-press to copy it into your notes as
   `CLAUDE_CODE_OAUTH_TOKEN`. Treat it like a password; it lasts about a year.

**iPhone:** there's no proper terminal; do this step later from any computer
(`npm install -g @anthropic-ai/claude-code` then `claude setup-token`). Until then videos use the
built-in scene library.

Usage: a 9-minute video is ~65 scenes, which uses a big share of a Pro plan's 5-hour limit; Max
is more comfortable for 4 videos a week. If the limit is hit mid-video, the remaining scenes use
built-in visuals and the run still finishes. `visuals.model: claude-sonnet-5-5` in `config.yaml`
uses less of the limit than the default `claude-opus-5-5`.

## 3. Google Cloud: YouTube access (15 min)
Open **console.cloud.google.com** (Desktop site).

1. **Create a project:** project picker at the top → **New project** → name `ariyamo` → Create.
   Make sure it's selected.
2. **Turn on the APIs:** ☰ → APIs & Services → **Library**. Search **YouTube Data API v3** →
   Enable. Go back, search **YouTube Analytics API** → Enable.
3. **API key:** APIs & Services → **Credentials** → **+ Create credentials → API key**.
   Copy it into your notes as `YOUTUBE_API_KEY`.
4. **Consent screen** (Google Auth Platform). Google only enables **Publish app** once the app has
   a home page, a privacy policy and an authorized domain. The repo includes these pages; you just
   switch them on:
   1. **Turn on GitHub Pages:** GitHub repo (Desktop site) → **Settings → Pages** → Source:
      **Deploy from a branch** → Branch **main**, folder **/docs** → Save. After 1–2 minutes this
      opens: `https://swaraj-prabhakar.github.io/ariyamo-science-agent/`
   2. **Branding page:** fill in:
      - App name: `Ariyamo Agent`
      - User support email: your Gmail (from the list)
      - App logo: **leave empty** (uploading a logo makes Google demand full verification)
      - Application home page: `https://swaraj-prabhakar.github.io/ariyamo-science-agent/`
      - Privacy policy: `https://swaraj-prabhakar.github.io/ariyamo-science-agent/privacy.html`
      - Terms of service: `https://swaraj-prabhakar.github.io/ariyamo-science-agent/terms.html`
      - Authorized domains → **Add domain**: `swaraj-prabhakar.github.io`
      - Developer contact email: your Gmail
      - Tap **Save** at the bottom.
   3. **Data access page:** don't add any scopes. The agent asks for them when you log in in step 4.
   4. **Audience page:** user type **External** → **Publish app** → Confirm. It should now say
      **In production**. Google may show "needs verification"; that's fine for your own use.
      You'll just see an "unverified app" warning when you log in.
   - **If Publish app is still greyed out,** read the message next to it and tell Claude what it says.
     Or stay in **Testing**: add your Gmail under **Test users**, and know that the YouTube login
     then expires every 7 days, so you'd redo step 4 and update `YT_REFRESH_TOKEN` weekly
     (about 3 minutes). The `check` task tells you when it has expired.
5. **OAuth client:** Credentials → **+ Create credentials → OAuth client ID**.
   - Application type: **Web application**.
   - Under **Authorized redirect URIs**, add exactly `https://developers.google.com/oauthplayground`
   - Create, then copy the **Client ID** (`YT_CLIENT_ID`) and **Client secret** (`YT_CLIENT_SECRET`)
     into your notes.

## 4. Get the YouTube login token (5 min)
Open **developers.google.com/oauthplayground** (Desktop site).

1. Tap the ⚙️ gear (top right) → tick **Use your own OAuth credentials** → paste your
   Client ID and Client secret → Close.
2. On the left, in **Step 1**, find the box *"Input your own scopes"* and paste this line:
   ```
   https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube https://www.googleapis.com/auth/youtube.force-ssl https://www.googleapis.com/auth/yt-analytics.readonly
   ```
3. Tap **Authorize APIs**. Pick your Google account, and if asked, the **Ariyamo Science**
   channel. If it warns "Google hasn't verified this app", tap **Advanced → Go to Ariyamo Agent
   (unsafe)**. It's your own app. Allow everything.
4. Back in the Playground, **Step 2** → **Exchange authorization code for tokens**.
5. Copy the **Refresh token** (starts with `1//`) into your notes as `YT_REFRESH_TOKEN`.

## 5. Put the keys in GitHub (5 min)
Open **github.com/swaraj-prabhakar/ariyamo-science-agent** (Desktop site) → **Settings →
Secrets and variables → Actions → New repository secret**. Add these five, one at a time
(name exactly as written, value from your notes):

| Name | Value |
|---|---|
| `GEMINI_API_KEY` | step 2 |
| `CLAUDE_CODE_OAUTH_TOKEN` | step 2b |
| `YOUTUBE_API_KEY` | step 3.3 |
| `YT_CLIENT_ID` | step 3.5 |
| `YT_CLIENT_SECRET` | step 3.5 |
| `YT_REFRESH_TOKEN` | step 4.5 |

Secrets stay hidden even though the repo is public. You can delete the notes afterwards.

## 6. Test it (5 min)
In the repo: **Actions** tab → **agent** (left list) → **Run workflow** → set `task` to
**check** → Run workflow. Open the run when it appears (about 3–4 minutes):
- Every line should say `OK`. The YouTube login line should show **Ariyamo Science**.
- `FAIL` on the login: redo step 4 and update `YT_REFRESH_TOKEN`.
- `FAIL` on Analytics only: that's normal for a brand-new channel with no views yet.

## 7. Pick the Malayalam voice
1. Run workflow with `task` = **voices**.
2. When it finishes, scroll to **Artifacts** at the bottom of the run page → download
   **voice-samples** → unzip (Files app) → listen to the 8 voices.
3. To change the voice (currently Orus): repo → `config.yaml` → ✏️ edit → change
   `voice: Orus` to your choice → **Commit changes**.

## 8. First real runs
Run the workflow with these tasks, one at a time, waiting for each to finish:
1. **analyze**: learns from the reference channel (5–10 min).
2. **branding**: uploads the banner and About text. Download the **branding** artifact, then in
   the YouTube app → Your channel → ✏️ → set **logo.png** as the profile picture.
3. **make-long** with `publish_mode` = **draft**: makes one long video plus 3 Shorts and uploads
   them as private drafts (about 2 hours). Watch them in the **YouTube Studio** app. If you like
   them, publish or schedule them there.
4. When you're happy with the quality: **autopilot** (default `publish_mode` = scheduled).
   From then on, videos publish on their own at their scheduled times.

## 9. Let it run itself (10 min)
**A. A GitHub token for the trigger.** GitHub → your photo → Settings → Developer settings →
**Fine-grained tokens → Generate new token**:
- Repository access: *Only select repositories* → `ariyamo-science-agent`
- Permissions → Repository → **Actions: Read and write**
- Generate, and copy the token (starts with `github_pat_`).

**B. A free web cron service** that can send POST requests with headers, e.g. **cron-job.org**
(create an account in the browser). Create a job:
- URL: `https://api.github.com/repos/swaraj-prabhakar/ariyamo-science-agent/actions/workflows/autopilot.yml/dispatches`
- Schedule: every day at **01:30**, time zone **Asia/Kolkata**
- Advanced → Request method **POST**
- Headers:
  - `Authorization: Bearer github_pat_…` (your token)
  - `Accept: application/vnd.github+json`
  - `Content-Type: application/json`
- Request body: `{"ref":"main","inputs":{"task":"autopilot","max_uploads":"4"}}`
- The job succeeds when GitHub answers **204**.

Make two more jobs the same way:
- **13:30** daily, same body.
- Every **6 hours**, body `{"ref":"main","inputs":{"task":"maintain"}}`

## 10. Still needed: YouTube's API audit
Until Google approves the audit, videos uploaded through the API stay **private** even after
their scheduled time. Apply in Google Cloud → APIs & Services → YouTube Data API v3 → Quotas
→ the audit / quota-extension form link (Desktop site). Meanwhile you can publish the private
videos yourself from the YouTube Studio app with one tap each.

## Checking on it from your phone
- **GitHub app → repo → Actions:** each run, with a summary of the queue at the bottom.
- **YouTube Studio app → Content:** upcoming videos with their scheduled times. Edit or delete
  anything before it publishes.
- If a run fails, open it and run **check** again. It tells you which key or login broke.
