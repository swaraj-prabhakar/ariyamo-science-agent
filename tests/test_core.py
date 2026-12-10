from datetime import datetime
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
    assert all((b - a).total_seconds() >= 2.5 * 86400 for a, b in zip(longs, longs[1:]))
    shorts = scheduler.next_slots("short", 4, start=start)
    assert all(11 <= s.hour <= 21 for s in shorts)
