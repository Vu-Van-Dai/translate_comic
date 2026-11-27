"""SFX sound types: picking a face by the kind of sound (comic/photoshop/sfx_sound.py)."""

from pathlib import Path

import pytest

from comic.photoshop.sfx_sound import pick
from comic.typesetting.render import load_styles, sound_styles, voice_uses

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("word,sound", [
    ("RẦM", "impact"), ("BỐP!", "impact"), ("ĐÙNG", "explosion"), ("BÙM", "explosion"),
    ("XOẸT", "slash"), ("VÚT", "motion"), ("VÈO VÈO", "motion"), ("CỘC CỘC", "small"),
    ("TÁCH", "small"), ("CHỤT", "pop"), ("ẦM ẦM", "rumble"), ("ẦM!", "heavy"),
    ("AAAAA", "long"), ("Ừừừ", "long"), ("lấp lánh", "glow"),
])
def test_a_vietnamese_sfx_word_gets_its_sound(word, sound):
    assert pick(word) == sound


def test_a_word_set_as_written_is_soft_and_an_unknown_word_takes_the_default():
    assert pick("thình thịch", keep_case=True) == "soft"
    assert pick("khẽ khàng", keep_case=True) == "soft"     # unknown, lower case
    assert pick("QUẪY") is None                              # unknown caps: series default


def test_every_preset_sound_and_voice_names_a_face_that_ships_with_the_project():
    fonts = ROOT / "assets" / "fonts"
    profile = ROOT / "profiles" / "_presets" / "manga.yaml"
    sounds = sound_styles(profile)
    assert {"impact", "explosion", "slash", "motion", "soft", "small", "long"} <= set(sounds)
    for name, spec in sounds.items():
        assert (fonts / spec["font"]).exists(), f"sound {name}: {spec['font']} missing"
    styles = load_styles(profile)
    for name in ("offpanel", "scream", "flashback", "sign"):
        assert name in styles and name in voice_uses(profile)
        assert (fonts / styles[name].font).exists()
    assert styles["flashback"].uppercase is False and styles["sign"].uppercase is True
    assert styles["offpanel"].stroke_em > 0          # speech on the art needs its outline


def test_a_series_overrides_one_sound_without_restating_the_rest(tmp_path):
    presets = tmp_path / "_presets"
    presets.mkdir()
    for f in (ROOT / "profiles" / "_presets").glob("*.yaml"):
        (presets / f.name).write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
    series = tmp_path / "Some Series"
    series.mkdir()
    (series / "fonts.yaml").write_text("preset: manga\nsounds:\n  impact: {font: Bungee-Regular.ttf}\n",
                                       encoding="utf-8")
    sounds = sound_styles(series / "fonts.yaml")
    assert sounds["impact"]["font"] == "Bungee-Regular.ttf"
    assert sounds["explosion"]["font"] == "ProtestStrike-Regular.ttf"
