"""Editing decisions: how long each shot holds, how it moves, how it cuts.

Until 2026-11-23 a recipe cycled its motions and transitions by image
order (punch, shake, zoom, drift, punch ...) and cut every N beats wherever
that fell. The operator: choose "the cutting rhythm based on image content
and music structure instead of alternating effects according to image order".

- **Content** (``content_of``): what the shot shows -- a close face, a group,
  a tall or wide picture, a busy action drawing, or a plain scene -- from the
  face detector (``framing``) and the drawing's edge density.
- **Motion** (``choose_motion``): from the content, the music at that moment
  (section energy, how hard the beat at the cut hits) and the recipe's own
  allowed motions -- a close face pushes in slowly, or punches on a strong
  beat in a loud section; a group pulls back or drifts; a tall panel pans
  down; an action drawing shakes on a hit. Never the same motion three shots
  running.
- **Rhythm** (``cut_grid``): cuts land on beats -- on bar starts for shots of
  a bar or more -- and every section change of the track gets a cut, so the
  picture changes when the music does. Loud sections cut twice as fast in a
  fast recipe, but hold a full bar at each phrase start (every 4 bars) so a
  run of quick cuts breathes; quiet sections hold longer in a slow recipe.
- **Transitions** (``choose_transition``): the recipe's showy switch at a
  section change or on a strong beat, a plain cut (or its soft switch)
  elsewhere -- instead of a fixed rotation.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from comic.video.schemas import Motion, Transition

#: Largest face height / picture height at or above which a shot is a close-up.
CLOSE_FACE = 0.22
#: Picture height / width beyond which it is tall (pans down) or wide (pans across).
TALL, WIDE = 1.9, 0.8
#: Section energy above which a section is loud, below which it is quiet.
LOUD, QUIET = 0.55, 0.3
#: A beat at least this strong (0..1) is a hit worth a punch or a flashy switch.
STRONG_BEAT = 0.6
MAX_SHOT = 8.0
#: Bars per phrase (a fast edit holds one bar at each phrase start).
PHRASE_BARS = 4


@dataclass
class Content:
    kind: str            # close | group | tall | wide | action | scene
    faces: int = 0
    face_share: float = 0.0
    edges: float = 0.0
    aspect: float = 1.0  # height / width


def content_of(path: Path, crop: tuple[int, int, int, int] | None = None) -> Content:
    """What one image (or a crop of it) shows."""
    import cv2
    from PIL import Image

    from comic.video.framing import subjects

    with Image.open(path) as im:
        W, H = im.size
        x1, y1, x2, y2 = crop or (0, 0, W, H)
        g = np.asarray(im.convert("L").crop((x1, y1, x2, y2)).resize((256, max(1, round(256 * (y2 - y1) / max(1, x2 - x1))))))
    try:
        s = subjects(Path(path)).within(x1, y1, x2, y2)
        faces = s.faces
    except Exception:  # noqa: BLE001 - no detector
        faces = []
    h, w = y2 - y1, x2 - x1
    share = max((f.h / h for f in faces), default=0.0)
    edges = float((cv2.Canny(g, 80, 180) > 0).mean())
    aspect = h / max(w, 1)
    if share >= CLOSE_FACE:
        kind = "close"
    elif aspect >= TALL:
        kind = "tall"
    elif len(faces) >= 2:
        kind = "group"
    elif aspect <= WIDE:
        kind = "wide"
    elif edges >= 0.16 and share < 0.1:
        kind = "action"
    else:
        kind = "scene"
    return Content(kind, len(faces), round(share, 3), round(edges, 3), round(aspect, 3))


#: Motion preferences per content: (calm, loud, loud on a strong beat).
PREFER: dict[str, tuple[list[Motion], list[Motion], list[Motion]]] = {
    "close": ([Motion.ZOOM_IN, Motion.DRIFT], [Motion.ZOOM_IN, Motion.DRIFT, Motion.PUNCH],
              [Motion.PUNCH, Motion.ZOOM_IN, Motion.SHAKE]),
    "group": ([Motion.ZOOM_OUT, Motion.DRIFT, Motion.PAN_RIGHT], [Motion.DRIFT, Motion.ZOOM_OUT, Motion.ZOOM_IN],
              [Motion.PUNCH, Motion.ZOOM_IN, Motion.DRIFT]),
    "tall": ([Motion.PAN_DOWN, Motion.ZOOM_IN, Motion.DRIFT], [Motion.PAN_DOWN, Motion.ZOOM_IN],
             [Motion.PAN_DOWN, Motion.PUNCH]),
    "wide": ([Motion.PAN_RIGHT, Motion.PAN_LEFT, Motion.DRIFT], [Motion.PAN_RIGHT, Motion.ZOOM_IN],
             [Motion.PUNCH, Motion.PAN_RIGHT]),
    "action": ([Motion.ZOOM_IN, Motion.DRIFT], [Motion.SHAKE, Motion.PUNCH, Motion.ZOOM_IN],
               [Motion.SHAKE, Motion.PUNCH]),
    "scene": ([Motion.DRIFT, Motion.ZOOM_IN, Motion.ZOOM_OUT], [Motion.ZOOM_IN, Motion.DRIFT],
              [Motion.PUNCH, Motion.ZOOM_IN]),
}


def choose_motion(c: Content, allowed: list[Motion], energy: float, hit: float,
                  recent: list[Motion]) -> Motion:
    """The shot's motion: by content and music, within the recipe's ``allowed``."""
    calm, loud, strong = PREFER.get(c.kind, PREFER["scene"])
    order = strong if (energy >= LOUD and hit >= STRONG_BEAT) else loud if energy >= LOUD else calm
    # Then the rest of the content's preferences, then the recipe's own list.
    options = list(dict.fromkeys(order + loud + calm + list(allowed)))
    options = [m for m in options if m in allowed] or list(allowed) or [Motion.ZOOM_IN]
    # Pans left/right alternate rather than repeat.
    if Motion.PAN_RIGHT in options and recent and recent[-1] is Motion.PAN_RIGHT and Motion.PAN_LEFT in allowed:
        options.insert(0, Motion.PAN_LEFT)
    for m in options:
        if not (len(recent) >= 2 and recent[-1] is m and recent[-2] is m):
            return m
    return options[0]


def choose_transition(allowed: list[Transition], section_change: bool, hit: float, index: int) -> Transition:
    """The switch into a shot: showy at a section change or on a hit, plain otherwise."""
    if index == 0 or not allowed:
        return Transition.CUT
    showy = [t for t in allowed if t not in (Transition.CUT, Transition.FADE)]
    plain = [t for t in allowed if t in (Transition.CUT, Transition.FADE)]
    if section_change and showy:
        return showy[0]
    if hit >= STRONG_BEAT and showy:
        return showy[index % len(showy)]
    return plain[0] if plain else allowed[index % len(allowed)]


def best_start(info: dict, struct: dict, seconds: float) -> float:
    """Where in the track the video starts: a bar start in the loudest stretch,
    preferring one that opens a section (the video begins as the music turns)."""
    energy, dur = info.get("energy") or [], float(info["duration"])
    bars = struct.get("bars") or info.get("beats") or [0.0]
    starts = {round(a, 3) for a, _b, _e in struct.get("sections", [])}
    span = max(1, int(round(seconds)))
    best, best_t = -1.0, bars[0]
    for b in bars:
        if b + seconds > dur - 0.3:
            break
        window = energy[int(b): int(b) + span]
        if len(window) < span * 0.9:
            continue
        score = sum(window) / len(window) * (1.08 if round(b, 3) in starts else 1.0)
        if score > best + 1e-9:
            best, best_t = score, b
    return round(float(best_t), 3)


def cut_grid(info: dict, struct: dict, start: float, shots: int, beats_per_shot: int, target: float,
             fast: bool) -> list[tuple[float, float, int, bool]]:
    """Shot lengths on the music: [(seconds, section energy, hit 0..1, section change?)].

    Each shot runs ``beats_per_shot`` beats (halved in a loud section when the
    recipe is ``fast``, doubled in a quiet one when it is not), ends on a bar
    start when it is a bar or longer, and a section change always gets a cut.
    Stops at ``shots`` shots or when ``target`` seconds are filled. [] when
    the track has no beats (the caller keeps even lengths).
    """
    from comic.video.music import section_at

    beats = [b for b in (info.get("beats") or []) if b >= start - 1e-6]
    if len(beats) < 4:
        return []
    strength_all = struct.get("beat_strength") or []
    offset = len(info["beats"]) - len(beats)
    strength = strength_all[offset:] if strength_all else [0.5] * len(beats)
    bar_list = [round(b, 3) for b in struct.get("bars") or []]
    bars = set(bar_list)
    #: Phrase starts: every 4th bar. A fast edit holds a full bar there, so a
    #: run of quick cuts breathes once per phrase, as beat edits do.
    phrases = set(bar_list[::PHRASE_BARS])
    sections = struct.get("sections") or []
    bounds = {round(a, 3) for a, _b, _e in sections}
    out = []
    i = 0
    t_end = start + target
    while len(out) < shots and i < len(beats) - 1 and beats[i] < t_end - 0.5:
        sec_i, energy = section_at(sections, beats[i])
        n = beats_per_shot
        if fast and round(beats[i], 3) in phrases and i > 0:
            n = max(4, n)                       # breathe: a full bar at the phrase start
        elif fast and energy >= LOUD:
            n = max(2, n // 2)
        elif not fast and energy < QUIET:
            n = n * 2
        j = min(len(beats) - 1, i + n)
        # End on a bar start when the shot is a bar or more.
        if n >= 4 and round(beats[j], 3) not in bars:
            for d in (1, -1, 2, -2):
                k = j + d
                if i < k < len(beats) and round(beats[k], 3) in bars:
                    j = k
                    break
        # A section change inside the shot becomes its cut.
        for k in range(i + 2, j):
            if round(beats[k], 3) in bounds:
                j = k
                break
        while j > i + 1 and beats[j] - beats[i] > MAX_SHOT:
            j -= 1
        change = round(beats[i], 3) in bounds and i > 0
        hit = float(strength[i]) if i < len(strength) else 0.5
        out.append((round(beats[j] - beats[i], 3), energy, hit, change))
        i = j
    # A stub at the end (the target ran out mid-shot) joins the shot before it.
    if len(out) >= 2:
        typical = float(np.median([o[0] for o in out]))
        last, prev = out[-1], out[-2]
        if last[0] < 0.6 * typical and prev[0] + last[0] <= MAX_SHOT:
            out[-2:] = [(round(prev[0] + last[0], 3), prev[1], prev[2], prev[3])]
    return out
