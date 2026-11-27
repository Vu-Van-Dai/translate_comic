"""Which kind of sound a Vietnamese SFX is, from how it is spelt (Phase 5, 2026-11-19).

The face an SFX is set in follows its sound (``sounds:`` in fonts.yaml):
a blow in a heavy brush face, a whoosh in a fast rough one, a heartbeat in
a soft round hand. The SFX answer may name the sound (``SfxItem.sound``);
when it does not, this picks one from the word -- a fixed table, no model,
as Pear (k-omiq/Pear, MIT) picks its sound types from kana spelling.

Vietnamese onomatopoeia are a small, stable vocabulary, so a word list does
most of the work; spelling rules catch the rest (a vowel held over three
letters is a long sound, a word repeated is a rumble or a small sound, a
lower-case word is soft). ``None`` means no rule matched: the series'
default SFX face.
"""

from __future__ import annotations

import re
import unicodedata

#: Syllables (lower case, with tones) that mark each sound. The first match
#: in the word, in this order, wins.
WORDS: dict[str, tuple[str, ...]] = {
    "explosion": ("đùng", "bùm", "oành", "ùm", "uỳnh", "đoàng", "bủm"),
    "heavy": ("ầm!", "ruỳnh"),
    "slash": ("xoẹt", "phập", "roẹt", "xoạt", "soạt", "chém", "xẹt", "phựt"),
    "motion": ("vút", "vèo", "vụt", "vù", "vọt", "lao", "phóng", "sượt", "xẹt"),
    "impact": ("rầm", "bốp", "bộp", "chát", "bịch", "huỵch", "phịch", "bụp", "đấm", "cốp", "hự", "rắc", "gõ", "đập"),
    "small": ("cộc", "tách", "cạch", "lách", "cách", "tích", "tắc", "két", "cọt", "kẹt", "lạch", "tạch", "leng", "keng",
              "ting", "tinh", "rột", "lộp", "độp", "tí", "tách"),
    "pop": ("chụt", "boing", "bíp", "pặc", "póc", "bóc", "bép", "chíp"),
    "glow": ("lấp", "lánh", "long", "lanh", "lóe", "chói", "rực"),
    "soft": ("thình", "thịch", "khúc", "khích", "sột", "soạt", "lạo", "xạo", "rì", "rào", "xào", "xạc", "hừm",
             "phù", "hức", "nấc", "sụt", "sịt", "khò", "ngáp", "rón"),
    "rumble": ("ầm", "rung", "ầm ầm", "ào", "rền", "gầm", "ục"),
}


def _syllables(text: str) -> list[str]:
    t = unicodedata.normalize("NFC", text).lower()
    return [s for s in re.split(r"[^\w]+", t) if s]


def _held(text: str) -> bool:
    """A vowel (any tone) held three times or more: AAAA, ỪỪỪ."""
    base = "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))
    return bool(re.search(r"([aeiouy])\1\1", base))


def pick(text: str, keep_case: bool = False) -> str | None:
    """The sound type for an SFX word, or None for the series' default face."""
    words = _syllables(text)
    if not words:
        return None
    joined = " ".join(words)
    for sound, marks in WORDS.items():
        for m in marks:
            if " " in m and m in joined:
                return sound
            if m.endswith("!"):
                if m.rstrip("!") in words and "!" in text and len(words) == 1:
                    return sound
                continue
            if m in words:
                return sound
    if _held(text):
        return "long"
    # A word set as written (lower or mixed case) is a soft or continuous sound.
    if keep_case:
        return "soft"
    if len(words) >= 2 and len(set(words)) == 1:
        return "small" if len(words[0]) <= 3 else "rumble"
    return None
