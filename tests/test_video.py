"""`comic video`: the source rule, panels, plan validation, timing and frames."""

from __future__ import annotations

from pathlib import Path

import math

import numpy as np
import pytest
from PIL import Image
from pydantic import ValidationError

from comic.paths import ChapterPaths
from comic.video.music import snap_cuts
from comic.video.panels import page_panels, reading_order
from comic.video.render import Timeline, prepare, text_layer, wrap, _font
from comic.video.schemas import FPS, HEIGHT, WIDTH, Motion, Shot, TextRole, VideoPlan
from comic.video.source import ArtSource, ForbiddenSource, art_file, check_allowed
from comic.video.styles import styles


# -- the operator's rule: never translated dialogue -------------------------

@pytest.mark.parametrize("bad", [
    "workspace/S/Chapter_001/translated/003.webp",
    "library/S/Chapter_001/003.webp",
    "workspace/S/Chapter_001/photoshop/003.png",
])
def test_translated_pages_are_refused(bad):
    with pytest.raises(ForbiddenSource):
        check_allowed(Path(bad))


@pytest.mark.parametrize("good", [
    "workspace/S/Chapter_001/photoshop/003_art.png",
    "workspace/S/Chapter_001/cleaned/003.webp",
    "workspace/S/Chapter_001/original/003.jpg",
])
def test_art_cleaned_and_raw_pages_are_allowed(good):
    assert check_allowed(Path(good)) == Path(good)


def _page(path: Path, colour=(90, 90, 90)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (60, 80), colour).save(path)


def test_art_file_prefers_text_free_art_and_falls_back(tmp_path):
    paths = ChapterPaths("S", "1", root=tmp_path)
    _page(paths.original / "001.png")
    _page(paths.translated / "001.png")              # never a candidate
    assert art_file(paths, 1)[1] is ArtSource.ORIGINAL
    _page(paths.cleaned / "001.png")
    assert art_file(paths, 1)[1] is ArtSource.CLEANED
    _page(paths.workspace / "photoshop" / "001.png")  # the preview: not art
    assert art_file(paths, 1)[1] is ArtSource.CLEANED
    _page(paths.workspace / "photoshop" / "001_art.png")
    path, kind = art_file(paths, 1)
    assert kind is ArtSource.ART and path.name == "001_art.png"
    assert art_file(paths, 1, ArtSource.ORIGINAL)[1] is ArtSource.ORIGINAL


# -- panels -----------------------------------------------------------------

def _manga_page() -> np.ndarray:
    """White page, three dark panels: a wide one on top, two below (RTL)."""
    page = np.full((1000, 700, 3), 255, np.uint8)
    page[20:400, 20:680] = 60          # k1: top, full width
    page[420:980, 360:680] = 80        # k2: bottom right (read first in RTL)
    page[420:980, 20:340] = 100        # k3: bottom left
    return page


def test_panels_found_in_manga_reading_order():
    panels = page_panels(_manga_page(), 5, rtl=True)
    assert panels[0].id == "p005_k0" and panels[0].box == (0, 0, 700, 1000)
    boxes = [p.box for p in panels[1:]]
    assert len(boxes) == 3
    assert boxes[0][1] < 30 and boxes[0][2] - boxes[0][0] > 600   # top first
    assert boxes[1][0] > boxes[2][0]                                # right before left


def test_reading_order_left_to_right_for_western_pages():
    boxes = [(0, 0, 100, 100), (200, 0, 300, 100)]
    assert reading_order(boxes, rtl=False)[0] == (0, 0, 100, 100)
    assert reading_order(boxes, rtl=True)[0] == (200, 0, 300, 100)


def test_full_bleed_page_is_one_panel():
    page = np.full((1000, 700, 3), 70, np.uint8)
    assert [p.id for p in page_panels(page, 1)] == ["p001_k0"]


# -- the plan ---------------------------------------------------------------

def _plan(**over) -> dict:
    shots = [{"panel": f"p00{i}_k0", "seconds": 7.0} for i in range(1, 5)]
    return {"style": "story", "shots": shots, "caption": "x"} | over


def test_plan_rejects_unknown_motion_and_short_lists():
    with pytest.raises(ValidationError):
        VideoPlan.model_validate(_plan(shots=[{"panel": "p001_k0", "seconds": 3, "motion": "spin"}] * 4))
    with pytest.raises(ValidationError):
        VideoPlan.model_validate(_plan(shots=[{"panel": "p001_k0", "seconds": 3}] * 3))


def test_plan_length_must_be_25_to_40_seconds():
    plan = VideoPlan.model_validate(_plan())
    plan.check_length()                                  # 28 s
    short = VideoPlan.model_validate(_plan(shots=[{"panel": "p001_k0", "seconds": 2}] * 5))
    with pytest.raises(ValueError):
        short.check_length()


def _retention_shots() -> list[dict]:
    text = lambda role, t: {"text": t, "role": role}
    return [
        {"panel": "p001_k0", "seconds": 2.5, "motion": "punch", "text": text("hook", "Cậu ấy khóc vì làm mất ví?")},
        {"panel": "p002_k0", "seconds": 4.0, "motion": "zoom_in", "text": text("caption", "Ngày đầu đại học")},
        {"panel": "p003_k0", "seconds": 4.0, "motion": "pan_down", "text": text("quote", "Tớ tìm cùng cậu")},
        {"panel": "p004_k0", "seconds": 1.2, "motion": "shake", "transition": "flash"},
        {"panel": "p005_k0", "seconds": 1.2, "motion": "punch", "transition": "zoom_blur"},
        {"panel": "p006_k0", "seconds": 8.0, "motion": "drift"},
        {"panel": "p007_k0", "seconds": 8.0, "motion": "zoom_out", "text": text("caption", "Tập sau: gặp lại nhau")},
    ]


def test_retention_structure_is_checked_only_when_asked():
    free = VideoPlan.model_validate(_plan())             # static shots, no text
    assert free.check_structure() == []
    good = VideoPlan.model_validate(_plan(structure="retention", shots=_retention_shots()))
    assert good.check_structure() == []


def test_retention_structure_names_what_is_missing():
    shots = _retention_shots()
    shots[0].pop("text")                                 # no hook
    shots[0]["seconds"] = 5.0                            # hook held too long
    shots[2].pop("text")                                 # only one subtitle left
    shots[4]["seconds"] = 3.0                            # one quick shot left
    shots[-1].pop("text")                                # no closing line
    shots[5]["motion"] = "static"
    problems = VideoPlan.model_validate(_plan(structure="retention", shots=shots)).check_structure()
    joined = " | ".join(problems)
    for needle in ("hook line", "holds 5.0s", "subtitled", "quick shots", "closing line", "shot(s) 6 are static"):
        assert needle in joined, needle


def test_hashtags_are_normalised():
    plan = VideoPlan.model_validate(_plan(hashtags=["#fyp", "manga"]))
    assert plan.hashtags == ["fyp", "manga"]
    with pytest.raises(ValidationError):
        VideoPlan.model_validate(_plan(hashtags=["two words"]))


def test_styles_include_the_requested_moods():
    names = set(styles())
    assert {"melancholic", "emotional", "drama", "comedy", "story", "beat"} <= names
    assert styles()["romantic"].adults_only


# -- timing -----------------------------------------------------------------

def test_cuts_snap_to_nearby_beats_and_keep_the_length():
    beats = [i * 0.6 for i in range(100)]
    out = snap_cuts([3.0, 3.1, 2.9], beats, start=0.0)
    assert abs(sum(out) - 9.0) < 1e-6
    cuts = np.cumsum(out)[:-1]
    assert all(min(abs(c - b) for b in beats) < 1e-6 for c in cuts)


def test_snap_never_collapses_a_shot():
    # Both cuts would land on the beat at 2.3 s, leaving the middle shot empty.
    assert snap_cuts([2.0, 0.4, 3.0], [2.3], start=0.0) == [2.0, 0.4, 3.0]


def _path(motion, strength=0.5, seconds=3.0, size=(1200, 2400), view=(1080, 1920), subjects=None, contain=False):
    from comic.video.camera import at, plan_move

    m = plan_move(motion, strength, seconds, size, view, subjects, seed=3, contain=contain)
    return [at(m, n / FPS) for n in range(int(seconds * FPS) + 1)]


@pytest.mark.parametrize("motion", list(Motion))
@pytest.mark.parametrize("strength", [0.0, 0.5, 1.0])
def test_every_motion_moves_smoothly_and_within_its_speed_limits(motion, strength):
    """No frame jumps: the operator saw shake redraw a random offset each frame
    and punch zoom 12-42% in 0.2 s (2026-11-23)."""
    for seconds in (0.8, 3.0):
        path = _path(motion, strength, seconds)
        zooms = [z for z, *_ in path]
        assert max(zooms) <= 1.20 and min(zooms) >= 1.0 - 1e-9
        for (z0, x0, y0, sx0, sy0), (z1, x1, y1, sx1, sy1) in zip(path, path[1:]):
            assert abs(z1 / z0 - 1) <= 0.012                         # <= 1.2% zoom per frame
            assert math.hypot(x1 - x0, y1 - y0) <= 0.012 * 1920       # travel per frame
            assert math.hypot(sx1 - sx0, sy1 - sy0) <= 0.015          # shake per frame, share of view
        assert max(abs(sx) for *_, sx, _ in path) <= 0.025
        # A path, not jitter: random offsets change direction every frame
        # (acceleration ~2x velocity); a smooth oscillation turns gradually.
        xs = np.array([sx for *_, sx, _ in path])
        v, acc = np.abs(np.diff(xs)).sum(), np.abs(np.diff(xs, 2)).sum()
        assert acc <= 0.8 * v + 1e-9


def test_punch_is_gentle_and_shake_settles():
    from comic.video.camera import PUNCH_SECONDS

    path = _path(Motion.PUNCH, 1.0, 3.0)
    landed = path[int(PUNCH_SECONDS * FPS)][0]
    assert 1.05 <= landed <= 1.12                                     # was up to 1.42 in 0.2 s
    shake = _path(Motion.SHAKE, 1.0, 3.0)
    assert max(abs(s[3]) for s in shake[-15:]) < 0.002                # settled by the end


def test_a_push_in_ends_on_the_face_and_never_cuts_it():
    from comic.video.camera import plan_move
    from comic.video.framing import Box, Subjects

    face = Box(800, 300, 1100, 600, 0.9)
    s = Subjects((1200, 2400), faces=[face], mass=(600, 1200))
    m = plan_move(Motion.ZOOM_IN, 0.6, 3.0, (1200, 2400), (1080, 1920), s)
    w, h = 1080 / m.zoom1, 1920 / m.zoom1
    x1, y1 = m.centre1[0] - w / 2, m.centre1[1] - h / 2
    assert x1 <= face.x1 and y1 <= face.y1 and x1 + w >= face.x2 and y1 + h >= face.y2
    assert m.centre0[1] < 1200                                        # the wide framing sits on the face's half


def test_the_window_keeps_faces_whole_and_does_not_cut_a_balloon():
    from comic.video.framing import Box, Subjects, window

    s = Subjects((1000, 3000), faces=[Box(100, 2200, 400, 2500, 0.9)],
                 bubbles=[Box(500, 1500, 900, 1800)], mass=(500, 1500))
    x, y = window(s, 1000, 1200)
    assert y <= 2200 and y + 1200 >= 2500                              # face inside
    assert not (y < 1800 < y + 1200 and y > 1500)                      # balloon not cut across its top


# -- frames -----------------------------------------------------------------

def test_vietnamese_text_never_breaks_a_word():
    font = _font("BeVietnamPro-Bold.ttf", 60)
    lines = wrap("Đang yên đang lành, tự dưng có thêm một đứa em trai", font, 840)
    assert lines and all(font.getlength(l) <= 840 for l in lines)
    assert " ".join(lines) == "Đang yên đang lành, tự dưng có thêm một đứa em trai"
    layer = text_layer("Anh xin lỗi, Ren.", TextRole.QUOTE, "BeVietnamPro-Bold.ttf")
    assert layer.width <= WIDTH and np.asarray(layer)[..., 3].max() == 255


def test_frames_are_full_size_and_refuse_translated_pages(tmp_path):
    art = tmp_path / "photoshop" / "001_art.png"
    _page(art, (200, 120, 40))
    shot = Shot(panel="p001_k0", seconds=2.0, motion="zoom_in")
    p = prepare(shot, art, (0, 0, 60, 80), 0.0, 2.0, [], "BeVietnamPro-Bold.ttf", 0)
    frame = Timeline([p], []).frame(1.0)
    assert frame.size == (WIDTH, HEIGHT)
    bad = tmp_path / "translated" / "001.png"
    _page(bad)
    with pytest.raises(ForbiddenSource):
        prepare(shot, bad, (0, 0, 60, 80), 0.0, 2.0, [], "BeVietnamPro-Bold.ttf", 0)


def test_split_shot_draws_two_images_and_other_chapters_resolve(tmp_path):
    from comic.video.gate import PanelIndex

    for ch, colour in (("2", (200, 30, 30)), ("5", (30, 30, 200))):
        p = ChapterPaths("S", ch, root=tmp_path)
        _page(p.original / "001.png", colour)
    index = PanelIndex(ChapterPaths("S", "2", root=tmp_path))
    info5, _ = index.find("p001_k0", "5")
    assert "Chapter_005" in info5["source"]
    shot = Shot(panel="p001_k0", seconds=2.0, panel2="p001_k0", chapter2="5")
    half = (WIDTH, HEIGHT // 2)
    info2, _ = index.find("p001_k0")
    top = prepare(shot, Path(info2["source"]), (0, 0, 60, 80), 0.0, 2.0, [], "BeVietnamPro-Bold.ttf", 0, "white", half)
    top.partner = prepare(shot, Path(info5["source"]), (0, 0, 60, 80), 0.0, 2.0, [], "BeVietnamPro-Bold.ttf", 1,
                          "white", half)
    frame = np.asarray(Timeline([top], []).frame(1.0))
    assert frame.shape == (HEIGHT, WIDTH, 3)
    assert frame[HEIGHT // 4, WIDTH // 2, 0] > 150        # top: chapter 2's red page
    assert frame[3 * HEIGHT // 4, WIDTH // 2, 2] > 150    # bottom: chapter 5's blue page


def test_translated_pages_only_where_the_series_allows(tmp_path, monkeypatch):
    import comic.video.source as source
    from comic.video.styles import SeriesVideo

    allowed = {"Open"}
    monkeypatch.setattr("comic.video.styles.series_video",
                        lambda s: SeriesVideo(allow_translated=s in allowed))
    assert check_allowed(Path("library/Open/Chapter_001/003.webp"))
    with pytest.raises(ForbiddenSource):
        check_allowed(Path("library/Closed/Chapter_001/003.webp"))
    assert source.default_source("Open") is ArtSource.TRANSLATED
    assert source.default_source("Closed") is ArtSource.ORIGINAL
    for series in ("Open", "Closed"):
        paths = ChapterPaths(series, "1", root=tmp_path)
        _page(paths.original / "001.png")
        _page(paths.library / "001.webp")
        assert art_file(paths, 1, ArtSource.TRANSLATED)[1] is (
            ArtSource.TRANSLATED if series == "Open" else ArtSource.ORIGINAL)


def test_named_videos_share_panels_but_not_gates(tmp_path):
    from comic.video.gate import VideoPaths

    paths = ChapterPaths("S", "1", root=tmp_path)
    plain, arc = VideoPaths(paths), VideoPaths(paths, "Arc_01-10")
    assert plain.panels == arc.panels
    assert arc.response("video_plan") != plain.response("video_plan")
    assert arc.final.name == "Arc_01-10" and plain.final.name == "Chapter_001"


# -- editing decisions (comic/video/edit.py, 2026-11-23) ----------------------

def _track(bpm=120.0, seconds=60.0, sections=((0, 20, 0.2), (20, 40, 0.8), (40, 60, 0.4))):
    beat = 60.0 / bpm
    beats = [round(i * beat, 3) for i in range(int(seconds / beat))]
    info = {"duration": seconds, "bpm": bpm, "beats": beats, "energy": [0.1] * int(seconds)}
    struct = {"bars": beats[::4], "beat_strength": [0.9 if i % 4 == 0 else 0.4 for i in range(len(beats))],
              "sections": [list(s) for s in sections]}
    return info, struct


def test_cuts_land_on_beats_bars_and_every_section_change():
    from comic.video.edit import cut_grid

    info, struct = _track()
    grid = cut_grid(info, struct, start=0.0, shots=100, beats_per_shot=4, target=60.0, fast=True)
    cuts, t = [], 0.0
    for secs, *_ in grid:
        t += secs
        cuts.append(round(t, 3))
    beats = set(info["beats"])
    assert all(c in beats for c in cuts)                                 # on the beat
    assert 20.0 in cuts and 40.0 in cuts                                 # the picture changes with the music
    quiet = [s for s, e, *_ in grid if e < 0.3]
    loud = [s for s, e, *_ in grid if e >= 0.55]
    assert np.median(quiet) > np.median(loud)                            # a fast recipe cuts faster when loud
    assert max(loud) > min(loud)                                         # ... but breathes at phrase starts
    assert all(secs <= 8.0 for secs, *_ in grid)
    assert [c for *_, c in grid].count(True) == 2


def test_motion_follows_the_picture_and_the_music_not_the_image_order():
    from comic.video.edit import Content, choose_motion

    allowed = [Motion.PUNCH, Motion.SHAKE, Motion.ZOOM_IN, Motion.DRIFT]
    close = Content("close", faces=1, face_share=0.4)
    assert choose_motion(close, allowed, energy=0.2, hit=0.3, recent=[]) is Motion.ZOOM_IN     # calm: slow push
    assert choose_motion(close, allowed, energy=0.8, hit=0.9, recent=[]) is Motion.PUNCH       # loud hit: punch
    tall = Content("tall", aspect=2.5)
    assert choose_motion(tall, [Motion.PAN_DOWN, Motion.ZOOM_IN], 0.4, 0.4, []) is Motion.PAN_DOWN
    # Never the recipe's forbidden motions, never three in a row.
    assert choose_motion(close, [Motion.DRIFT, Motion.ZOOM_OUT], 0.8, 0.9, []) in (Motion.DRIFT, Motion.ZOOM_OUT)
    third = choose_motion(close, allowed, 0.2, 0.3, [Motion.ZOOM_IN, Motion.ZOOM_IN])
    assert third is not Motion.ZOOM_IN


def test_showy_transitions_mark_section_changes_and_hits():
    from comic.video.edit import choose_transition
    from comic.video.schemas import Transition

    allowed = [Transition.GLITCH, Transition.CUT, Transition.FLASH]
    assert choose_transition(allowed, False, 0.9, 0) is Transition.CUT                 # first shot
    assert choose_transition(allowed, True, 0.2, 3) is Transition.GLITCH              # section change
    assert choose_transition(allowed, False, 0.2, 3) is Transition.CUT                # ordinary cut
    assert choose_transition(allowed, False, 0.9, 3) in (Transition.GLITCH, Transition.FLASH)


# -- music by mood (comic/video/mood.py, 2026-11-23) ---------------------------

def _tracks():
    from comic.video.music import Track

    return {
        "ballad": Track("ballad", "b.mp3", "Ballad", moods=["melancholic", "emotional", "us"]),
        "party": Track("party", "p.mp3", "Party", moods=["upbeat", "energetic", "kpop"]),
        "meme": Track("meme", "m.mp3", "Meme", moods=["comedy"]),
        "love": Track("love", "l.mp3", "Love", moods=["romantic", "soft"]),
        "unknown": Track("unknown", "u.mp3", "Unknown", moods=["kpop"]),   # a genre, no mood
    }


def test_a_sad_video_never_gets_a_cheerful_track(monkeypatch):
    from comic.video import mood

    monkeypatch.setattr(mood, "measured", lambda: {})
    monkeypatch.setattr(mood, "use_scores", lambda: {})
    monkeypatch.setattr(mood, "trends", lambda: {})
    t = _tracks()
    assert mood.fit(t["ballad"], "sad") > 0.8
    assert mood.fit(t["party"], "sad") == 0 and mood.fit(t["meme"], "sad") == 0
    assert mood.fit(t["ballad"], "funny") == 0 and mood.fit(t["meme"], "funny") == 1.0
    assert mood.fit(t["unknown"], "sad") == 0          # no mood known, no fit


def test_measured_energy_guards_and_clap_decides_untagged(monkeypatch):
    from comic.video import mood

    monkeypatch.setattr(mood, "use_scores", lambda: {})
    monkeypatch.setattr(mood, "trends", lambda: {})
    monkeypatch.setattr(mood, "measured", lambda: {
        "love": {"arousal": 0.95, "clap": {}},                                  # tagged soft, measured loud
        "unknown": {"arousal": 0.3, "clap": {"sad": 0.7, "emotional": 0.3}},
    })
    t = _tracks()
    assert mood.fit(t["love"], "chill") == 0                                    # too loud for a chill video
    assert mood.fit(t["unknown"], "sad") > 0.8


def test_variety_only_among_tracks_that_fit(monkeypatch):
    import random

    from comic.video import mood

    monkeypatch.setattr(mood, "measured", lambda: {})
    monkeypatch.setattr(mood, "use_scores", lambda: {})
    monkeypatch.setattr(mood, "trends", lambda: {})
    tracks = list(_tracks().values())
    uses = {"ballad": 5}                                                        # used a lot, still the only fit
    assert mood.pick(tracks, "sad", uses, random.Random(1)).id == "ballad"
    assert mood.video_mood(["sad"], Path("D:/x/halloween/Some")) == "tense"


def test_a_track_comic_edits_use_now_wins_among_equal_fits(monkeypatch):
    import random

    from comic.video import mood
    from comic.video.music import Track

    monkeypatch.setattr(mood, "measured", lambda: {})
    monkeypatch.setattr(mood, "use_scores", lambda: {})
    monkeypatch.setattr(mood, "trends", lambda: {"hot": {"score": 0.9}, "cold": {"score": 0.05}})
    hot, cold = Track("hot", "h.mp3", "Hot", moods=["melancholic"]), Track("cold", "c.mp3", "Cold", moods=["melancholic"])
    assert mood.fit(hot, "sad") > mood.fit(cold, "sad")
    assert mood.pick([cold, hot], "sad", {}, random.Random(0)).id == "hot"


def test_a_sung_song_wins_over_an_equally_fitting_instrumental(monkeypatch):
    import random

    from comic.video import mood
    from comic.video.music import Track

    monkeypatch.setattr(mood, "measured", lambda: {})
    monkeypatch.setattr(mood, "use_scores", lambda: {})
    monkeypatch.setattr(mood, "trends", lambda: {"piano": {"score": 0.9}})
    piano = Track("piano", "p.mp3", "Piano", moods=["melancholic", "instrumental"])
    song = Track("song", "s.mp3", "Song", moods=["melancholic", "us"])
    assert mood.fit(piano, "sad") > mood.fit(song, "sad")      # the piano fits better ...
    for seed in range(5):                                       # ... the song still wins
        assert mood.pick([piano, song], "sad", {}, random.Random(seed)).id == "song"
    # Only instrumentals fit: one of them is still used.
    assert mood.pick([piano], "sad", {}, random.Random(0)).id == "piano"


def test_trend_titles_and_view_counts_parse():
    import importlib.util

    spec = importlib.util.spec_from_file_location("music_trends", Path(__file__).resolve().parents[1] / "scripts" / "music_trends.py")
    mt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mt)
    assert mt.norm("Dracula (with JENNIE)") == mt.norm("DRACULA") == "dracula"
    assert mt.norm("Đẹp Nhất Là Em feat. X") == "dep nhat la em"
    assert mt._views("2.3B") == 2_300_000_000 and mt._views("15K") == 15_000 and mt._views(None) is None
