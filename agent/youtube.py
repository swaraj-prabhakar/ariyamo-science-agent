"""YouTube Data API v3 + YouTube Analytics API.

Public reads (channel analysis) need YOUTUBE_API_KEY.
Uploading, scheduling, captions, thumbnails, banner and analytics need OAuth:
put the OAuth client file from Google Cloud Console at secrets/client_secret.json
and run `python -m agent auth` once.
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from pathlib import Path

from .config import ROOT, cfg

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/youtube.force-ssl",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]
SECRETS = ROOT / "secrets"
TOKEN = SECRETS / "token.json"


# ---------------- auth ----------------
def oauth_credentials(interactive: bool = False):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    creds = None
    if TOKEN.exists() and TOKEN.read_text().strip():
        creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    elif os.getenv("YT_REFRESH_TOKEN"):
        # Phone-friendly setup: three secrets from Google's OAuth Playground instead of token.json
        creds = Credentials(None, refresh_token=os.environ["YT_REFRESH_TOKEN"].strip(),
                            token_uri="https://oauth2.googleapis.com/token",
                            client_id=os.environ["YT_CLIENT_ID"].strip(),
                            client_secret=os.environ["YT_CLIENT_SECRET"].strip(), scopes=SCOPES)
    if creds and not creds.valid and creds.refresh_token:
        creds.refresh(Request())
        if TOKEN.parent.exists():
            TOKEN.write_text(creds.to_json())
    if not creds or not creds.valid:
        if not interactive:
            raise RuntimeError("Not authorised. Run: python -m agent auth")
        from google_auth_oauthlib.flow import InstalledAppFlow
        flow = InstalledAppFlow.from_client_secrets_file(str(SECRETS / "client_secret.json"), SCOPES)
        creds = flow.run_local_server(port=0, open_browser=True)
        SECRETS.mkdir(exist_ok=True)
        TOKEN.write_text(creds.to_json())
        os.chmod(TOKEN, 0o600)
    return creds


def yt(oauth: bool = False):
    from googleapiclient.discovery import build
    if oauth or TOKEN.exists() and not os.getenv("YOUTUBE_API_KEY"):
        return build("youtube", "v3", credentials=oauth_credentials(), cache_discovery=False)
    key = os.getenv("YOUTUBE_API_KEY")
    if not key:
        raise RuntimeError("Set YOUTUBE_API_KEY in .env (Google Cloud Console -> APIs -> YouTube Data API v3 -> credentials)")
    return build("youtube", "v3", developerKey=key, cache_discovery=False)


def analytics():
    from googleapiclient.discovery import build
    return build("youtubeAnalytics", "v2", credentials=oauth_credentials(), cache_discovery=False)


# ---------------- public channel data ----------------
def iso_duration_seconds(d: str) -> int:
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", d or "")
    if not m:
        return 0
    dd, h, mi, s = (int(x or 0) for x in m.groups())
    return dd * 86400 + h * 3600 + mi * 60 + s


def channel_by_handle(handle: str) -> dict:
    r = yt().channels().list(part="snippet,statistics,contentDetails,brandingSettings", forHandle=handle.lstrip("@")).execute()
    if not r.get("items"):
        raise RuntimeError(f"channel {handle} not found")
    return r["items"][0]


def channel_videos(channel: dict, limit: int = 500) -> list[dict]:
    """All uploads with snippet, stats and duration. Shorts are flagged by duration (<=180 s)."""
    api = yt()
    uploads = channel["contentDetails"]["relatedPlaylists"]["uploads"]
    ids, token = [], None
    while len(ids) < limit:
        r = api.playlistItems().list(part="contentDetails", playlistId=uploads, maxResults=50, pageToken=token).execute()
        ids += [i["contentDetails"]["videoId"] for i in r["items"]]
        token = r.get("nextPageToken")
        if not token:
            break
    out = []
    for i in range(0, len(ids), 50):
        r = api.videos().list(part="snippet,statistics,contentDetails", id=",".join(ids[i:i + 50])).execute()
        for v in r["items"]:
            secs = iso_duration_seconds(v["contentDetails"]["duration"])
            pub = datetime.fromisoformat(v["snippet"]["publishedAt"].replace("Z", "+00:00"))
            out.append({
                "id": v["id"], "title": v["snippet"]["title"], "description": v["snippet"].get("description", ""),
                "tags": v["snippet"].get("tags", []), "published": pub.isoformat(), "seconds": secs,
                "is_short": secs <= 180, "views": int(v["statistics"].get("viewCount", 0)),
                "likes": int(v["statistics"].get("likeCount", 0)), "comments": int(v["statistics"].get("commentCount", 0)),
                "age_days": max(1, (datetime.now(timezone.utc) - pub).days),
                "thumb": (v["snippet"]["thumbnails"].get("maxres") or v["snippet"]["thumbnails"].get("high") or {}).get("url"),
            })
    return out


def transcript(video_id: str) -> str | None:
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
        api = YouTubeTranscriptApi()
        return " ".join(s.text for s in api.fetch(video_id, languages=["en", "en-US", "en-GB"]))
    except Exception:
        return None


# ---------------- analytics (own channel, OAuth) ----------------
def top_countries(days: int = 90) -> list[tuple[str, int]]:
    end = datetime.now(timezone.utc).date()
    start = end.fromordinal(end.toordinal() - days)
    r = analytics().reports().query(ids="channel==MINE", startDate=str(start), endDate=str(end),
                                    metrics="views", dimensions="country", sort="-views", maxResults=10).execute()
    return [(row[0], int(row[1])) for row in r.get("rows", [])]


def video_performance(video_id: str, days: int = 28) -> dict:
    end = datetime.now(timezone.utc).date()
    start = end.fromordinal(end.toordinal() - days)
    r = analytics().reports().query(
        ids="channel==MINE", startDate=str(start), endDate=str(end), filters=f"video=={video_id}",
        metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,subscribersGained").execute()
    if not r.get("rows"):
        return {}
    return dict(zip([h["name"] for h in r["columnHeaders"]], r["rows"][0]))


# ---------------- publishing (OAuth) ----------------
def upload_video(path: Path, meta: dict, publish_at: datetime | None, privacy: str | None = None) -> str:
    """Resumable upload. If publish_at is given the video stays private and
    YouTube publishes it automatically at that time (status.publishAt).
    Without publish_at it is uploaded with `privacy` (default: private draft)."""
    from googleapiclient.http import MediaFileUpload

    pub = cfg["publishing"]
    status = {
        "privacyStatus": "private" if publish_at else (privacy or pub.get("privacy_now", "private")),
        "selfDeclaredMadeForKids": cfg["channel"].get("made_for_kids", False),
        "containsSyntheticMedia": pub.get("contains_synthetic_media", True),
    }
    if publish_at:
        status["publishAt"] = publish_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    body = {
        "snippet": {"title": meta["title"][:100], "description": meta["description"][:5000],
                    "tags": meta.get("tags", [])[:30], "categoryId": pub.get("category_id", "28"),
                    "defaultLanguage": cfg["channel"].get("metadata_language", "en"),
                    "defaultAudioLanguage": cfg["channel"]["language"]},
        "status": status,
    }
    req = yt(oauth=True).videos().insert(part="snippet,status", body=body,
                                         media_body=MediaFileUpload(str(path), chunksize=8 * 1024 * 1024, resumable=True))
    resp = None
    while resp is None:
        st, resp = req.next_chunk()
        if st:
            print(f"  upload {int(st.progress() * 100)}%")
    return resp["id"]


def set_thumbnail(video_id: str, path: Path):
    from googleapiclient.http import MediaFileUpload
    yt(oauth=True).thumbnails().set(videoId=video_id, media_body=MediaFileUpload(str(path))).execute()


def upload_captions(video_id: str, srt: Path, lang: str = "en", name: str = "English"):
    from googleapiclient.http import MediaFileUpload
    yt(oauth=True).captions().insert(part="snippet", body={"snippet": {"videoId": video_id, "language": lang, "name": name}},
                                     media_body=MediaFileUpload(str(srt), mimetype="application/octet-stream")).execute()


def add_to_playlist(video_id: str, playlist_id: str):
    yt(oauth=True).playlistItems().insert(part="snippet", body={"snippet": {
        "playlistId": playlist_id, "resourceId": {"kind": "youtube#video", "videoId": video_id}}}).execute()


def post_comment(video_id: str, text: str):
    """Pinned-style first comment (pinning itself is not exposed by the API)."""
    yt(oauth=True).commentThreads().insert(part="snippet", body={"snippet": {
        "videoId": video_id, "topLevelComment": {"snippet": {"textOriginal": text}}}}).execute()


def set_banner_and_branding(banner: Path, description: str, keywords: str):
    from googleapiclient.http import MediaFileUpload
    api = yt(oauth=True)
    url = api.channelBanners().insert(media_body=MediaFileUpload(str(banner), mimetype="image/png")).execute()["url"]
    me = api.channels().list(part="brandingSettings", mine=True).execute()["items"][0]
    bs = me["brandingSettings"]
    bs.setdefault("image", {})["bannerExternalUrl"] = url
    bs.setdefault("channel", {}).update({"description": description, "keywords": keywords})
    api.channels().update(part="brandingSettings", body={"id": me["id"], "brandingSettings": bs}).execute()
