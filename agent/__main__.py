"""CLI.   python -m agent <command>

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
from datetime import datetime, timedelta

from . import pipeline, scheduler, store
from .config import DATA, cfg


def autopilot(days: int):
    """Idempotent: run it daily (cron / GitHub Actions). Fills the next `days`
    with long videos + shorts at the best slots, honouring the approval gate."""
    # refresh the style profile monthly so the agent keeps learning from results
    prof = DATA / "channel_profile.json"
    if not prof.exists() or datetime.now().timestamp() - prof.stat().st_mtime > 30 * 86400:
        try:
            from . import analyze
            analyze.run()
        except Exception as e:
            print(f"analysis skipped: {e}")

    horizon = datetime.now().astimezone() + timedelta(days=days)
    def queued(kind):
        return [r for r in store.list_(kind=kind) if r["status"] in ("rendered", "approved", "uploaded")
                and (not r["publish_at"] or datetime.fromisoformat(r["publish_at"]) > datetime.now().astimezone())]

    need_long = max(0, round(cfg["schedule"]["long_per_week"] * days / 7) - len(queued("long")))
    for _ in range(need_long):
        pipeline.produce("long")
    need_short = max(0, cfg["schedule"]["shorts_per_day"] * days - len(queued("short")))
    for _ in range(need_short):
        pipeline.produce("short")

    # give every unscheduled finished video a slot (longs first, then their shorts)
    for r in sorted(store.list_(status="rendered"), key=lambda r: r["kind"] != "long"):
        if not r["publish_at"]:
            slot = pipeline.assign_slot(r["id"])
            print(f"  {r['kind']:5} {slot:%a %d %b %H:%M}  {r['title']}")
    if not cfg["publishing"]["require_approval"]:
        for r in store.list_(status="rendered"):
            if r["publish_at"] and datetime.fromisoformat(r["publish_at"]) <= horizon:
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


def main():
    ap = argparse.ArgumentParser(prog="agent", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze"); a.add_argument("--handle", nargs="*"); a.add_argument("--max", type=int, default=400)
    sub.add_parser("auth")
    sub.add_parser("names")
    v = sub.add_parser("voices"); v.add_argument("--text"); v.add_argument("--voices", nargs="*")
    b = sub.add_parser("branding"); b.add_argument("--upload", action="store_true")
    i = sub.add_parser("ideas"); i.add_argument("--kind", default="long")
    m = sub.add_parser("make"); m.add_argument("kind", choices=["long", "short"]); m.add_argument("--topic"); m.add_argument("--angle", default="")
    s = sub.add_parser("slots"); s.add_argument("--kind", default="long"); s.add_argument("-n", type=int, default=5)
    sub.add_parser("queue")
    ap_ = sub.add_parser("approve"); ap_.add_argument("ids", nargs="*"); ap_.add_argument("--all", action="store_true")
    u = sub.add_parser("upload"); u.add_argument("id")
    au = sub.add_parser("autopilot"); au.add_argument("--days", type=int, default=7)
    sub.add_parser("maintain")
    args = ap.parse_args()

    if args.cmd == "analyze":
        from . import analyze
        analyze.run(args.handle, args.max)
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
        for name in args.voices or ["Charon", "Orus", "Fenrir", "Iapetus", "Algenib", "Alnilam", "Kore", "Gacrux"]:
            try:
                llm.speech_to_wav(text, out / f"{name}.wav", voice=name)
                print(f"  {out / (name + '.wav')}")
            except Exception as e:
                print(f"  {name}: {str(e)[:100]}")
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
        vid = pipeline.produce(args.kind, topic)
        print(f"\nreview output/{vid}/final.mp4 then: python -m agent approve {vid}")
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
        autopilot(args.days)
    elif args.cmd == "maintain":
        pipeline.maintain()


if __name__ == "__main__":
    main()
