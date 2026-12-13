"""CLI.   python -m agent <command>

  check                        test the API keys and YouTube login
  names                        suggest original names for your channel
  voices [--text T]            audition AI Studio voices reading Malayalam -> output/voices
  analyze [--handle @x ...]    study reference channel(s) -> data/channel_profile.json
  auth                         one-time OAuth login for uploading
  branding [--upload]          logo, banner, watermark, About text
  ideas [--kind long|short]    show the topic shortlist
  make long|short [--topic T]  produce one video (+ spin-off shorts for long)
  slots [--kind long] [-n 5]   show the next best publish times
  queue                        list everything the agent has made
  approve <id>... [--all]      approve rendered videos -> scheduled upload
  upload <id>                  upload now with its scheduled publish time
  autopilot [--days 7]         keep the calendar full: plan, produce, schedule
  maintain                     post engagement comments, pull analytics
"""
from __future__ import annotations

import argparse
import json
import os
import time
import sys
from datetime import datetime, timedelta
from pathlib import Path

from . import llm, pipeline, scheduler, store
from .config import DATA, cfg


def _profile_age_days() -> float:
    """Days since the last channel analysis (stored in the file, not its mtime,
    because CI checkouts reset modification times)."""
    p = DATA / "channel_profile.json"
    if not p.exists():
        return 1e9
    try:
        when = json.loads(p.read_text()).get("analysed_at")
        return (datetime.now() - datetime.fromisoformat(when)).total_seconds() / 86400 if when else 1e9
    except Exception:
        return 1e9


def _quota_notice(e):
    msg = f"Paused: {e}. The next run after the reset continues where this one stopped."
    print("\n" + msg)
    if os.getenv("GITHUB_ACTIONS"):  # shows as a yellow note on the run page
        print("::warning title=AI Studio daily quota::" + msg.replace("\n", " ")[:900])


def autopilot(days: int = 7, max_uploads: int | None = None, budget_minutes: float | None = None):
    """Idempotent: run it daily (cron, or the GitHub Actions workflow). Fills the next
    `days` with long videos + shorts at the best slots, honouring the approval gate.

    max_uploads:    cap on videos uploaded this run (YouTube's daily API quota); a long
                    video counts 1 + its spin-off shorts.
    budget_minutes: stop starting new videos when the next one would not finish in time
                    (GitHub-hosted jobs are killed after 6 h)."""
    t0 = time.monotonic()
    ci = cfg.get("ci", {})
    est = {"long": ci.get("minutes_per_long", 110), "short": ci.get("minutes_per_short", 12)}
    cost = {"long": 1 + cfg["production"]["shorts_per_long"], "short": 1}
    uploads_left = max_uploads if max_uploads is not None else 10 ** 6

    # files rendered by an earlier run that no longer exist (CI runners are wiped)
    for r in store.list_():
        if r["status"] in ("rendered", "approved") and not (Path(r["dir"]) / "final.mp4").exists():
            store.update(r["id"], status="failed", error="render files missing (runner was reset before upload)")

    for r in store.list_(status="paused"):
        if not Path(r["dir"]).exists():
            store.update(r["id"], status="failed", error="paused work was lost (cache expired); starting fresh")

    # refresh the style profile monthly so the agent keeps learning
    if _profile_age_days() > 30:
        try:
            from . import analyze
            analyze.run()
        except Exception as e:
            print(f"analysis skipped: {e}")

    def queued(kind):
        return [r for r in store.list_(kind=kind) if r["status"] in ("rendered", "approved", "uploaded")
                and (not r["publish_at"] or datetime.fromisoformat(r["publish_at"]) > datetime.now().astimezone())]

    def can_start(kind):
        if cost[kind] > uploads_left:
            return False
        if budget_minutes and (time.monotonic() - t0) / 60 + est[kind] > budget_minutes:
            return False
        return True

    try:
        # first finish videos paused by AI Studio's daily quota (longs first)
        for r in sorted(store.list_(status="paused"), key=lambda r: (r["kind"] != "long", r["created"])):
            if not can_start(r["kind"]):
                break
            pipeline.produce(resume=r["id"])
            uploads_left -= cost[r["kind"]]
        need_long = max(0, round(cfg["schedule"]["long_per_week"] * days / 7) - len(queued("long")))
        for _ in range(need_long):
            if not can_start("long"):
                print("long video budget reached for this run; the next run continues")
                break
            pipeline.produce("long")
            uploads_left -= cost["long"]
        need_short = max(0, cfg["schedule"]["shorts_per_day"] * days - len(queued("short")))
        for _ in range(need_short):
            if not can_start("short"):
                print("shorts budget reached for this run; the next run continues")
                break
            pipeline.produce("short")
            uploads_left -= cost["short"]
    except llm.DailyQuota as e:
        _quota_notice(e)  # stop making videos; still schedule/upload what is finished

    # give every unscheduled finished video a slot (longs first, then their shorts)
    for r in sorted(store.list_(status="rendered"), key=lambda r: r["kind"] != "long"):
        if not r["publish_at"]:
            slot = pipeline.assign_slot(r["id"])
            print(f"  {r['kind']:5} {slot:%a %d %b %H:%M}  {r['title']}")
    if not require_approval():
        for r in store.list_(status="rendered"):
            store.update(r["id"], status="approved")
    for r in sorted(store.list_(status="approved"), key=lambda r: r["kind"] != "long"):
        try:
            pipeline.upload(r["id"])
        except Exception as e:
            print(f"upload failed for {r['id']}: {e}")
            store.update(r["id"], error=str(e)[:500])
    pipeline.maintain()
    pending = store.list_(status="rendered")
    if pending:
        print(f"\n{len(pending)} video(s) waiting for approval: python -m agent queue / approve <id>")


def check():
    """Verify every key and login, with a plain-language result for each."""
    ok = True
    def line(good, what, detail=""):
        nonlocal ok
        ok &= bool(good)
        print(f"{'OK  ' if good else 'FAIL'}  {what}" + (f": {detail}" if detail else ""))
    from . import llm, youtube
    try:
        r = llm.text("Reply with the single word: ready", fast=True, temperature=0)
        line(True, "Gemini API key (Google AI Studio)", r.strip()[:30])
        print(f"      scripts: {llm.model('text')} | small jobs: {llm.model('text_fast')} | images: {llm.model('image')}")
    except Exception as e:
        line(False, "Gemini API key (Google AI Studio)", str(e)[:900])
        try:
            print("      models your key lists:", ", ".join(n for n in llm.available_models() if n.startswith("gemini")))
        except Exception:
            pass
    try:
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            llm.speech_to_wav("നമസ്കാരം, ഇത് അറിയാമോ സയൻസ്.", f"{d}/t.wav")
        line(True, "Malayalam narration (AI Studio speech)", llm._tts_model())
    except Exception as e:
        line(False, "Malayalam narration (AI Studio speech)", str(e)[:300])
    from . import scenegen
    if not os.getenv("CLAUDE_CODE_OAUTH_TOKEN"):
        print("note  Claude 3D scenes: CLAUDE_CODE_OAUTH_TOKEN not set, so videos use the built-in scene library")
    elif not scenegen.cli():
        line(False, "Claude Code CLI", "not installed (npm install -g @anthropic-ai/claude-code)")
    else:
        try:
            import tempfile
            with tempfile.TemporaryDirectory() as tmp:
                sysf = Path(tmp) / "s.txt"
                sysf.write_text("Reply with exactly the word asked for.")
                ans, _ = scenegen._claude(sysf, "Reply with the single word: ready", Path(tmp), timeout=180)
            line(True, "Claude subscription login (3D scenes)", f"{scenegen._model()}: {str(ans).strip()[:20]}")
        except Exception as e:
            line(False, "Claude subscription login (3D scenes)", str(e)[:300])
    try:
        refs = cfg.get("reference", {}).get("channels", [])
        ch = youtube.channel_by_handle(refs[0]) if refs else None
        line(True, "YouTube API key", f"can read {ch['snippet']['title']}" if ch else "")
    except Exception as e:
        line(False, "YouTube API key", str(e)[:150])
    try:
        me = youtube.yt(oauth=True).channels().list(part="snippet,statistics", mine=True).execute()["items"][0]
        line(True, "YouTube login (uploads)", f"signed in as channel '{me['snippet']['title']}'")
        if me["snippet"]["title"].strip().lower() != (cfg["channel"].get("name") or "").strip().lower():
            print(f"      note: config says '{cfg['channel'].get('name')}'. If that's the wrong channel, redo the login and pick the right one")
    except Exception as e:
        line(False, "YouTube login (uploads)", str(e)[:150])
    try:
        youtube.top_countries(days=28)
        line(True, "YouTube Analytics access")
    except Exception as e:
        line(False, "YouTube Analytics access", str(e)[:150])
    print("\nall good" if ok else "\nfix the FAIL lines above (see docs/phone-setup.md)")
    if not ok:
        raise SystemExit(1)


def require_approval() -> bool:
    env = os.getenv("AGENT_REQUIRE_APPROVAL")
    return cfg["publishing"]["require_approval"] if env is None else env.lower() in ("1", "true", "yes")


def main():
    ap = argparse.ArgumentParser(prog="agent", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze"); a.add_argument("--handle", nargs="*"); a.add_argument("--max", type=int, default=400)
    sub.add_parser("auth")
    sub.add_parser("names")
    sub.add_parser("check")
    v = sub.add_parser("voices"); v.add_argument("--text"); v.add_argument("--voices", nargs="*")
    b = sub.add_parser("branding"); b.add_argument("--upload", action="store_true")
    i = sub.add_parser("ideas"); i.add_argument("--kind", default="long")
    m = sub.add_parser("make"); m.add_argument("kind", choices=["long", "short"]); m.add_argument("--topic"); m.add_argument("--angle", default="")
    s = sub.add_parser("slots"); s.add_argument("--kind", default="long"); s.add_argument("-n", type=int, default=5)
    sub.add_parser("queue")
    ap_ = sub.add_parser("approve"); ap_.add_argument("ids", nargs="*"); ap_.add_argument("--all", action="store_true")
    u = sub.add_parser("upload"); u.add_argument("id")
    au = sub.add_parser("autopilot"); au.add_argument("--days", type=int, default=7)
    au.add_argument("--max-uploads", type=int); au.add_argument("--budget-minutes", type=float)
    sub.add_parser("maintain")
    po = sub.add_parser("prune-output"); po.add_argument("--yes", action="store_true")
    args = ap.parse_args()

    if args.cmd == "analyze":
        from . import analyze
        analyze.run(args.handle, args.max)
    elif args.cmd == "check":
        check()
    elif args.cmd == "names":
        from . import branding
        for n in branding.suggest_names():
            print(f"{n['name']:28} {n.get('why', '')}" + (f"   ⚠ {n['clash']}" if n.get("clash") else ""))
        print('\nput your choice in config.yaml -> channel.name, then run: python -m agent branding')
    elif args.cmd == "voices":
        from . import llm
        from .config import OUT
        print("AI Studio TTS models for your key:", ", ".join(llm.tts_models()) or "none found")
        print("using:", llm._tts_model())
        text = args.text or ("ഒരു ബ്ലാക്ക് ഹോളിലേക്ക് നിങ്ങൾ വീണാൽ, അവസാനമായി കാണുന്നത് "
                             "ഈ പ്രപഞ്ചത്തിന്റെ മുഴുവൻ ഭാവിയുമായിരിക്കും. പക്ഷേ, ആരും പറയാത്ത ഒരു ഭാഗമുണ്ട്.")
        out = OUT / "voices"
        out.mkdir(parents=True, exist_ok=True)
        made = 0
        for name in args.voices or ["Charon", "Orus", "Fenrir", "Iapetus", "Algenib", "Alnilam", "Kore", "Gacrux"]:
            try:
                llm.speech_to_wav(text, out / f"{name}.wav", voice=name)
                print(f"  {out / (name + '.wav')}")
                made += 1
            except Exception as e:
                print(f"  {name}: {str(e)[:400]}")
        if not made:
            sys.exit("no voice samples were made; see the errors above")
        print("listen, then set models.voice in config.yaml")
    elif args.cmd == "auth":
        from . import youtube
        youtube.oauth_credentials(interactive=True)
        print("authorised; token saved in secrets/token.json")
    elif args.cmd == "branding":
        from . import branding
        out = branding.run()
        if args.upload:
            from . import youtube
            c = json.loads((out / "copy.json").read_text())
            youtube.set_banner_and_branding(out / "banner.png", c["description"], c["keywords"])
            print("banner + About uploaded. Upload logo.png as the profile picture and watermark.png under "
                  "Studio > Customisation > Branding (not available in the API).")
    elif args.cmd == "ideas":
        from . import ideas
        print(json.dumps(ideas.pick(args.kind), indent=2))
    elif args.cmd == "make":
        topic = {"topic": args.topic, "angle": args.angle, "working_title": args.topic} if args.topic else None
        paused = [r for r in store.list_(status="paused", kind=args.kind) if Path(r["dir"]).exists()]
        try:
            if paused and not topic:
                vid = pipeline.produce(resume=paused[0]["id"])
            else:
                vid = pipeline.produce(args.kind, topic)
            print(f"\nreview output/{vid}/final.mp4 then: python -m agent approve {vid}")
        except llm.DailyQuota as e:
            _quota_notice(e)
    elif args.cmd == "prune-output":
        if not (args.yes or os.getenv("CI")):
            sys.exit("deletes everything in output/ except paused videos; add --yes")
        pipeline.prune_output()
    elif args.cmd == "slots":
        for t in scheduler.next_slots(args.kind, args.n):
            print(f"{t:%a %d %b %Y %H:%M %Z}")
    elif args.cmd == "queue":
        for r in store.list_():
            when = datetime.fromisoformat(r["publish_at"]).strftime("%a %d %b %H:%M") if r["publish_at"] else "-"
            print(f"{r['status']:9} {r['kind']:5} {when:16} {r['id']}  {r['title'] or ''}"
                  + (f"  https://youtu.be/{r['youtube_id']}" if r["youtube_id"] else "") + (f"  ERR {r['error'][:60]}" if r["error"] else ""))
    elif args.cmd == "approve":
        rows = store.list_(status="rendered") if args.all else [store.get(i) for i in args.ids]
        ids = [r["id"] for r in sorted(rows, key=lambda r: r["kind"] != "long")]
        for vid in ids:
            r = store.get(vid)
            if not r["publish_at"]:
                pipeline.assign_slot(vid)
            store.update(vid, status="approved")
            print(f"approved {vid} -> {store.get(vid)['publish_at']}")
        print("they upload on the next `autopilot` run, or run `upload <id>` now")
    elif args.cmd == "upload":
        pipeline.upload(args.id)
    elif args.cmd == "autopilot":
        autopilot(args.days, args.max_uploads, args.budget_minutes)
    elif args.cmd == "maintain":
        pipeline.maintain()


if __name__ == "__main__":
    main()
