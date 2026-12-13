from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from agent import captions, scheduler
from agent.youtube import iso_duration_seconds


def test_iso_duration():
    assert iso_duration_seconds("PT9M41S") == 581
    assert iso_duration_seconds("PT1H2M3S") == 3723
    assert iso_duration_seconds("PT45S") == 45


def test_word_timing_is_monotonic_and_scene_exact():
    scenes = [{"narration": "One two three."}, {"narration": "Four, five six seven eight."}]
    ws = captions.words_timed(scenes, [2.0, 3.0])
    assert [w for *_, w in ws][0] == "One" and len(ws) == 8
    assert all(a[1] <= b[0] + 1e-9 for a, b in zip(ws, ws[1:]))
    assert abs(ws[3][0] - 2.0) < 1e-9  # second scene starts exactly at its audio start


def test_srt(tmp_path):
    p = captions.srt([{"narration": "Hello there. General science facts are fun to hear today."}], [5.0], tmp_path / "c.srt")
    txt = p.read_text()
    assert txt.startswith("1\n00:00:00,000 --> ") and "Hello there." in txt


def test_slots_spaced_and_in_future():
    start = datetime(2026, 12, 7, 9, tzinfo=ZoneInfo("America/New_York"))  # a Monday
    longs = scheduler.next_slots("long", 3, start=start)
    assert len(longs) == 3 and all(s > start for s in longs)
    per_week = scheduler.cfg["schedule"]["long_per_week"]
    assert all((b - a).total_seconds() >= 7 / per_week * 0.75 * 86400 - 1 for a, b in zip(longs, longs[1:]))
    four_weeks = scheduler.next_slots("long", per_week * 4, start=start)
    assert four_weeks[-1] - four_weeks[0] < timedelta(days=28)  # keeps the weekly volume
    shorts = scheduler.next_slots("short", 4, start=start)
    assert all(11 <= s.hour <= 21 for s in shorts)


def test_translated_subtitles_stay_inside_their_scene(tmp_path):
    scenes = [{"narration": "ഒന്ന് രണ്ട്", "subtitle": "One two three four five six."},
              {"narration": "മൂന്ന്", "subtitle": "Seven eight."}]
    assert captions.translated(scenes)
    ch = captions.chunks(scenes, [3.0, 2.0], max_words=4)
    assert [c[2] for c in ch] == ["One two three four", "five six.", "Seven eight."]
    assert ch[1][1] <= 3.0 and ch[2][0] >= 3.0  # no chunk crosses the scene cut
    ass = captions.ass_karaoke(scenes, [3.0, 2.0], tmp_path / "c.ass", 1080, 1920).read_text()
    assert "SEVEN EIGHT." in ass and "\\c&H" not in ass  # English shown, no per-word highlight
    assert "ഒന്ന്" not in captions.srt(scenes, [3.0, 2.0], tmp_path / "c.srt").read_text()


def test_pillar_rotation_follows_weights(monkeypatch):
    from agent import ideas, store
    history = []
    monkeypatch.setattr(store, "recent_pillars", lambda n=12: list(reversed(history))[:n])
    for _ in range(46):
        history.append(ideas.next_pillar()["name"])
    counts = {p["name"]: history.count(p["name"]) for p in ideas.pillars()}
    assert counts["Kerala stories and facts"] > counts["Space and physics"] > counts["Science of everyday life"] - 1
    assert counts["Space and physics"] <= 46 * 0.2  # space is one topic among many
    assert all(a != b for a, b in zip(history, history[1:]))  # no back-to-back repeats


def test_quota_info_tells_daily_from_per_minute():
    from agent import llm
    day = Exception("429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'details': [{'@type': 'type.googleapis.com/google.rpc.QuotaFailure', "
                    "'violations': [{'quotaId': 'GenerateRequestsPerDayPerProjectPerModel-FreeTier'}]}]}}")
    minute = Exception("429 RESOURCE_EXHAUSTED. {'error': {'details': [{'violations': [{'quotaId': 'GenerateRequestsPerMinutePerProjectPerModel-FreeTier'}]}, "
                       "{'@type': 'type.googleapis.com/google.rpc.RetryInfo', 'retryDelay': '37s'}]}}")
    assert llm.quota_info(day)["per_day"] and llm.quota_info(day)["quota"]
    q = llm.quota_info(minute)
    assert not q["per_day"] and q["delay"] == 37.0
    assert llm.quota_info(Exception("limit: 0, model: x 429"))["zero"]


def test_tts_batches_stay_within_chapter_and_size():
    from agent import audio
    from agent.config import cfg
    cfg["models"]["tts_batch_lines"] = 3
    scenes = [{"narration": "x" * 50, "chapter": c} for c in "aaaaabbc"]
    groups = audio._batches(scenes, list(range(len(scenes))))
    assert groups == [[0, 1, 2], [3, 4], [5, 6], [7]]
    assert audio._batches(scenes, [0, 2, 3]) == [[0], [2, 3]]  # only consecutive missing lines share a request
