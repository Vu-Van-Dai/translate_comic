"""Music chosen for the video's mood, not for variety (the operator, 2026-11-23).

``folder.assign`` used to take the least-used tracks first and only then
prefer a mood match -- so a sad edit could get a cheerful song, and a track
rarely used in comic edits could win because it was "due".

Now every track carries a mood profile and every video a mood, and a track
must *fit* before variety counts:

- **Moods** are one small vocabulary (``MOODS``). The library's tags map onto
  it (``TAG_MOODS``; genre tags such as ``kpop`` say nothing about mood and
  are dropped). For a known song the tags are the most reliable signal --
  measured 2026-11-23: an audio-text model (LAION CLAP, ``clap-htsat-unfused``)
  read sung pop such as "Summertime Sadness" as happy, while it read
  instrumentals well (Gymnopédie: sad; Fluffing a Duck: funny).
- **Measured from the audio** (``scripts/music_moods.py``, cached in
  ``assets/music/.analysis/moods.json``): *arousal* 0..1 from loudness,
  tempo, onset density and brightness, relative to the whole library; the
  CLAP mood scores. Arousal guards the fit (a sad or chill video refuses a
  loud, fast track; an energetic one refuses a soft one); CLAP decides only
  for a track with no mood tag and breaks ties otherwise.
- **Real use, live** (``trend``): ``scripts/music_trends.py`` scores each
  track 0..1 from comic / BL edits on TikTok that use it (recent ones weigh
  most), how many TikTok videos use the sound and whether that is rising,
  and YouTube Music charts and views; the score is a bonus on the fit.
  Without a trends file, the saved reference edits stand in.
- **Compatibility** (``COMPAT``): how well a track's mood serves a video's
  mood, 0..1; 0 forbids (sad video + happy, cute, funny or energetic track).

``pick`` spreads use only among the tracks that fit well (``GOOD_FIT``).
"""

from __future__ import annotations

import ast
import json
import math
import random
import re
from functools import lru_cache
from pathlib import Path

MOODS = ["sad", "emotional", "romantic", "cute", "happy", "energetic", "tense", "funny", "chill"]

#: Library tags -> moods (genre tags are not moods).
TAG_MOODS = {
    "melancholic": "sad", "sad": "sad", "emotional": "emotional", "drama": "emotional",
    "romantic": "romantic", "soft": "romantic", "cute": "cute", "upbeat": "happy", "pop": "happy",
    "happy": "happy", "energetic": "energetic", "phonk": "energetic", "rap": "energetic", "remix": "energetic",
    "tense": "tense", "spooky": "tense", "halloween": "tense", "comedy": "funny", "chill": "chill",
}

#: How well a track of mood (column) serves a video of mood (row). 0 = never.
COMPAT: dict[str, dict[str, float]] = {
    "sad":       {"sad": 1.0, "emotional": 0.8, "romantic": 0.4, "chill": 0.3},
    "emotional": {"emotional": 1.0, "sad": 0.8, "romantic": 0.7, "chill": 0.4, "energetic": 0.3, "tense": 0.2},
    "romantic":  {"romantic": 1.0, "emotional": 0.7, "chill": 0.6, "cute": 0.5, "happy": 0.5, "sad": 0.3},
    "cute":      {"cute": 1.0, "happy": 0.8, "funny": 0.7, "romantic": 0.4, "chill": 0.3},
    "happy":     {"happy": 1.0, "cute": 0.7, "funny": 0.6, "energetic": 0.6, "romantic": 0.4, "chill": 0.3},
    "energetic": {"energetic": 1.0, "happy": 0.5, "tense": 0.5, "funny": 0.2},
    "tense":     {"tense": 1.0, "energetic": 0.5, "emotional": 0.3, "sad": 0.2},
    "funny":     {"funny": 1.0, "cute": 0.7, "happy": 0.7, "energetic": 0.4},
    "chill":     {"chill": 1.0, "romantic": 0.6, "happy": 0.4, "emotional": 0.4, "cute": 0.4, "sad": 0.2},
}
#: Arousal a video of this mood will take (outside: refused).
AROUSAL = {
    "sad": (0.0, 0.62), "emotional": (0.0, 0.85), "romantic": (0.0, 0.75), "chill": (0.0, 0.6),
    "cute": (0.15, 0.9), "happy": (0.3, 1.0), "energetic": (0.5, 1.0), "funny": (0.2, 1.0), "tense": (0.2, 1.0),
}
#: Tracks fitting at least GOOD_FIT, and within NEAR_BEST of the best, may be
#: picked; variety (least used first) chooses among them.
GOOD_FIT, NEAR_BEST = 0.6, 0.35
#: Weight of the CLAP reading against the tags, and of real use.
CLAP_WEIGHT, USE_WEIGHT = 0.2, 0.2


def video_mood(recipe_moods: list[str], folder: Path | None = None) -> str:
    """A video's mood: from its folder's occasion when it names one, else the
    recipe's first mood that is a mood (``caption_sad`` -> sad)."""
    name = (folder.name + " " + folder.parent.name).lower() if folder else ""
    for key, mood in (("halloween", "tense"), ("valentine", "romantic"), ("meme", "funny"),
                      ("noel", "happy"), ("năm mới", "happy"), ("trung thu", "happy")):
        if key in name:
            return mood
    for m in recipe_moods:
        mood = m if m in MOODS else TAG_MOODS.get(m)
        if mood:
            return mood
    return "happy"


def moods_file() -> Path:
    from comic.video.music import music_dir

    return music_dir() / ".analysis" / "moods.json"


@lru_cache(maxsize=1)
def measured() -> dict:
    """{track id: {"arousal": 0..1, "clap": {mood: p}}} from ``scripts/music_moods.py``."""
    f = moods_file()
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


@lru_cache(maxsize=1)
def use_scores() -> dict[str, float]:
    """{TikTok music id: 0..1} -- how much the saved comic/BL reference edits use a sound
    (log of their summed plays, against the most used)."""
    from comic.paths import project_root

    plays: dict[str, int] = {}
    for f in (project_root() / "workspace" / "_references" / "tiktok").glob("*/*.json"):
        try:
            j = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(j, dict) or not j.get("music_id"):
            continue
        st = j.get("stats") or {}
        try:
            st = ast.literal_eval(st) if isinstance(st, str) else st
            n = int(st.get("playCount", 0))
        except (ValueError, SyntaxError, AttributeError):
            n = 0
        plays[str(j["music_id"])] = plays.get(str(j["music_id"]), 0) + max(n, 1)
    top = max((math.log10(v + 1) for v in plays.values()), default=1.0)
    return {k: math.log10(v + 1) / top for k, v in plays.items()}


def music_id(track) -> str | None:
    m = re.search(r"(\d{12,})", track.source or "")
    return m.group(1) if m else None


def profile(track) -> dict[str, float]:
    """The track's mood weights (sum 1): its tags, blended with the CLAP
    reading -- CLAP alone when it has no mood tag."""
    tags = [TAG_MOODS[t] for t in track.moods if t in TAG_MOODS]
    clap = (measured().get(track.id) or {}).get("clap") or {}
    w = {m: 0.0 for m in MOODS}
    if tags:
        for t in tags:
            w[t] += 1.0 / len(tags)
        for m, p in clap.items():
            if m in w:
                w[m] = (1 - CLAP_WEIGHT) * w[m] + CLAP_WEIGHT * p
    elif clap:
        for m, p in clap.items():
            if m in w:
                w[m] = p
    total = sum(w.values()) or 1.0
    return {m: v / total for m, v in w.items()}


def fit(track, mood: str) -> float:
    """How well ``track`` serves a ``mood`` video, 0..1 (0: never)."""
    prof = profile(track)
    if not any(prof.values()):
        return 0.0
    compat = COMPAT[mood]
    main = max(prof, key=prof.get)
    if compat.get(main, 0.0) == 0.0:
        return 0.0                                  # its main mood is forbidden here
    score = sum(p * compat.get(m, 0.0) for m, p in prof.items())
    arousal = (measured().get(track.id) or {}).get("arousal")
    if arousal is not None:
        lo, hi = AROUSAL[mood]
        if not lo <= arousal <= hi:
            return 0.0
    score += USE_WEIGHT * trend(track)
    return round(score, 4)


@lru_cache(maxsize=1)
def trends() -> dict:
    """``assets/music/.analysis/trends.json`` (``scripts/music_trends.py report``)."""
    from comic.video.music import music_dir

    f = music_dir() / ".analysis" / "trends.json"
    return (json.loads(f.read_text(encoding="utf-8")).get("tracks") or {}) if f.exists() else {}


def trend(track) -> float:
    """0..1: how much comic edits and the charts use this track now -- the live
    score when ``music_trends.py`` has run, else the saved reference edits."""
    live = trends().get(track.id)
    if live and "score" in live:
        return float(live["score"])
    mid = music_id(track)
    return use_scores().get(mid, 0.0) if mid else 0.0


def instrumental(track) -> bool:
    """Tagged ``instrumental`` in library.yaml: no singing or rap in it."""
    return "instrumental" in track.moods


def pick(tracks: list, mood: str, uses: dict[str, int], rng: random.Random) -> object | None:
    """The track for a ``mood`` video. Every track that fits well (at least
    ``GOOD_FIT``, and within ``NEAR_BEST`` of the best) may be picked; among
    them the least used so far, the better fit breaking ties -- variety only
    among tracks that fit. (A single track scoring 1.0 must not take every
    video: measured 2026-11-23, one "soft" song won 5 of 7 romantic folders
    when the pool was "within 0.12 of the best".)"""
    scored = [(fit(t, mood), t) for t in tracks]
    scored = [(s, t) for s, t in scored if s > 0]
    if not scored:
        return None
    best = max(s for s, _ in scored)
    pool = [(s, t) for s, t in scored if s >= min(best, max(GOOD_FIT, best - NEAR_BEST))]
    # A sung song before an instrumental that fits as well (the operator,
    # 2026-11-26: "why is it all instrumental?" -- piano pieces carry clean
    # single-mood tags, so they topped every sad/romantic ranking).
    pool = [(s, t) for s, t in pool if not instrumental(t)] or pool
    low = min(uses.get(t.id, 0) for _, t in pool)
    pool = [(s, t) for s, t in pool if uses.get(t.id, 0) == low]
    top = max(s for s, _ in pool)
    return rng.choice([t for s, t in pool if s >= top - 0.1])
