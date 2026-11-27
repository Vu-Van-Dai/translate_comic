"""The virtual camera: one planned, eased move per shot, inside speed limits.

The first camera (``render.camera`` until 2026-11-23) computed each frame on
its own: ``shake`` drew a fresh random offset every frame, so the picture
jumped back and forth instead of shaking along a path, and ``punch`` zoomed
12-42% within 0.2 s -- far too hard for comic art (the operator, 2026-11-23).

Now a shot's motion is planned once, as a ``Move`` from a start framing to an
end framing (AutoFlip's way: decide the path for the whole shot, then
follow it), and every frame is a point on that path:

- zoom and travel follow an ease-in-out curve from start to end, so the
  camera starts and stops softly and never changes direction;
- the amount of travel is capped by a **speed limit** per second of shot
  (``ZOOM_RATE``, ``PAN_RATE``, ``DRIFT_RATE``), so a short shot moves a
  little rather than racing;
- ``punch`` lands a 5-11% push in ``PUNCH_SECONDS`` (0.6 s) with an ease-out, then
  creeps on slowly;
- ``shake`` is a decaying oscillation along two fixed directions (two sines
  with phases set once per shot) -- smooth, continuous, settling in under a
  second, at most ~2% of the frame;
- the end framing comes from ``framing`` -- the push-in ends on the main
  face, and no framing cuts a face or a balloon when another placement does
  not.

Coordinates: a framing is a zoom (>= 1, against the shot's base view) and a
centre, in the pixels of the shot's crop. For a ``contain`` shot (the whole
crop on a backdrop) the centre is the point the zoom closes in on.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from comic.video.framing import Subjects, window
from comic.video.schemas import Motion

#: Speed limits, per second of shot.
ZOOM_RATE = 0.035        # zoom gained per second on a slow push / pull
PAN_RATE = 0.22          # a deliberate pan: view heights (or widths) per second
DRIFT_RATE = 0.025       # a float: view sizes per second
#: Zoom amounts at strength 0 and 1 (before the speed limit).
ZOOM_MIN, ZOOM_SPAN = 0.04, 0.10
PUNCH_MIN, PUNCH_SPAN, PUNCH_SECONDS, PUNCH_CREEP = 0.05, 0.06, 0.6, 0.01
#: Shake: amplitude (share of the view's width), frequencies (Hz), settle (s).
SHAKE_MIN, SHAKE_SPAN, SHAKE_HZ, SHAKE_SETTLE = 0.005, 0.010, (3.2, 4.9), 0.5
#: Room a moving camera keeps beyond the base view so it never runs out of picture.
ROOM = 1.04


def ease_in_out(p: float) -> float:
    """Sine ease: zero speed at both ends, peak speed pi/2 times the average."""
    p = min(1.0, max(0.0, p))
    return 0.5 - 0.5 * math.cos(math.pi * p)


def ease_out(p: float) -> float:
    """Sine ease-out: lands softly, peak speed pi/2 times the average."""
    p = min(1.0, max(0.0, p))
    return math.sin(math.pi / 2 * p)


@dataclass
class Move:
    motion: Motion
    seconds: float
    zoom0: float = 1.0
    zoom1: float = 1.0
    centre0: tuple[float, float] = (0.0, 0.0)
    centre1: tuple[float, float] = (0.0, 0.0)
    #: Extra zoom landed at the start (``punch``).
    punch: float = 0.0
    #: Shake amplitude, share of the view's width, and its two directions' phases.
    shake: float = 0.0
    phase: tuple[float, float] = (0.0, 0.0)


def at(m: Move, t: float) -> tuple[float, float, float, float, float]:
    """(zoom, centre x, centre y, shake x, shake y) at ``t`` s into the shot.

    Shake offsets are shares of the current view's width/height."""
    p = ease_in_out(t / m.seconds if m.seconds else 1.0)
    zoom = m.zoom0 + (m.zoom1 - m.zoom0) * p
    cx = m.centre0[0] + (m.centre1[0] - m.centre0[0]) * p
    cy = m.centre0[1] + (m.centre1[1] - m.centre0[1]) * p
    if m.punch:
        zoom *= 1 + m.punch * ease_out(t / PUNCH_SECONDS) + PUNCH_CREEP * max(0.0, t - PUNCH_SECONDS)
    sx = sy = 0.0
    if m.shake:
        a = m.shake * math.exp(-t / SHAKE_SETTLE)
        f1, f2 = SHAKE_HZ
        sx = a * (math.sin(2 * math.pi * f1 * t + m.phase[0]) + 0.35 * math.sin(2 * math.pi * f2 * t + m.phase[1]))
        sy = a * 0.7 * (math.sin(2 * math.pi * f2 * t + m.phase[1]) + 0.35 * math.sin(2 * math.pi * f1 * t))
    return zoom, cx, cy, sx, sy


def _clamp_centre(c: tuple[float, float], size: tuple[float, float], view: tuple[float, float],
                  zoom: float) -> tuple[float, float]:
    """The nearest centre at which a ``view / zoom`` window lies inside ``size``."""
    w, h = view[0] / zoom, view[1] / zoom
    W, H = size
    x = min(max(c[0], w / 2), W - w / 2) if W > w else W / 2
    y = min(max(c[1], h / 2), H - h / 2) if H > h else H / 2
    return x, y


def _limit(a: tuple[float, float], b: tuple[float, float], most: float) -> tuple[float, float]:
    """``b``, moved back towards ``a`` so the step is at most ``most`` px."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    d = math.hypot(dx, dy)
    if d <= most or d == 0:
        return b
    k = most / d
    return a[0] + dx * k, a[1] + dy * k


def plan_move(motion: Motion, strength: float, seconds: float, size: tuple[float, float],
              view: tuple[float, float], subjects: Subjects | None, seed: int = 0,
              contain: bool = False) -> Move:
    """The move for one shot.

    ``size`` is the crop's size, ``view`` the base window (largest 9:16 inside
    the crop for ``cover``; the crop itself for ``contain``), both in crop
    pixels; ``subjects`` are what is in the crop.
    """
    s = min(1.0, max(0.0, strength))
    T = max(seconds, 0.3)
    W, H = size
    vw, vh = view
    if subjects is not None and not contain and (W > vw + 1 or H > vh + 1):
        x, y = window(subjects, vw, vh)
        base = (x + vw / 2, y + vh / 2)
    else:
        base = (W / 2, H / 2)
    focus = subjects.focus if subjects is not None and (subjects.faces or contain) else base
    rng = _Phases(seed)
    m = Move(motion, T, centre0=base, centre1=base)
    if motion is Motion.STATIC:
        return m

    if motion in (Motion.ZOOM_IN, Motion.ZOOM_OUT):
        amount = min(ZOOM_MIN + ZOOM_SPAN * s, ZOOM_RATE * T + 0.02)
        near = 1.0 + amount
        # The tight framing: the best window at that size, near the focus.
        if subjects is not None and not contain:
            x, y = window(subjects, vw / near, vh / near)
            tight = (x + vw / near / 2, y + vh / near / 2)
        else:
            tight = focus
        tight = _limit(base, tight, DRIFT_RATE * 4 * T * vh)
        wide_c = _clamp_centre(base, size, view, 1.0)
        tight = _clamp_centre(tight, size, view, near)
        if motion is Motion.ZOOM_IN:
            m.zoom0, m.zoom1, m.centre0, m.centre1 = 1.0, near, wide_c, tight
        else:
            m.zoom0, m.zoom1, m.centre0, m.centre1 = near, 1.0, tight, wide_c
        return m

    if motion in (Motion.PAN_LEFT, Motion.PAN_RIGHT, Motion.PAN_UP, Motion.PAN_DOWN):
        vertical = motion in (Motion.PAN_UP, Motion.PAN_DOWN)
        reach = PAN_RATE * T * (vh if vertical else vw) * (0.4 + 0.6 * s)
        zoom = 1.0
        slack = (H - vh) if vertical else (W - vw)
        if slack < 0.08 * (vh if vertical else vw) and not contain:
            # No room along that axis: make some, a little.
            zoom = ROOM + 0.04 * s
            slack = ((H - vh / zoom) if vertical else (W - vw / zoom))
        travel = min(reach, max(0.0, slack)) if not contain else min(reach, 0.05 * (vh if vertical else vw))
        sign = 1 if motion in (Motion.PAN_DOWN, Motion.PAN_RIGHT) else -1
        # Centre the travel on the subjects' side of the picture.
        mid = focus if subjects is not None and subjects.faces else base
        a = (mid[0] - sign * travel / 2, mid[1]) if not vertical else (mid[0], mid[1] - sign * travel / 2)
        b = (a[0] + sign * travel, a[1]) if not vertical else (a[0], a[1] + sign * travel)
        if not contain:
            a, b = _clamp_centre(a, size, view, zoom), _clamp_centre(b, size, view, zoom)
        m.zoom0 = m.zoom1 = zoom
        m.centre0, m.centre1 = a, b
        return m

    if motion is Motion.PUNCH:
        m.punch = PUNCH_MIN + PUNCH_SPAN * s
        near = (1 + m.punch) * (1 + PUNCH_CREEP * T)
        target = focus if subjects is not None and subjects.faces else base
        if not contain:
            target = _clamp_centre(_limit(base, target, 0.15 * vh), size, view, near)
        m.centre1 = target
        # The push lands fast; the re-centring follows the whole shot, gently.
        return m

    if motion is Motion.SHAKE:
        m.zoom0 = m.zoom1 = ROOM + 0.02 * s
        m.shake = SHAKE_MIN + SHAKE_SPAN * s
        m.phase = (rng.next(), rng.next())
        if not contain:
            m.centre0 = m.centre1 = _clamp_centre(base, size, view, m.zoom0 * (1 + 2.5 * m.shake))
        return m

    if motion is Motion.DRIFT:
        m.zoom0, m.zoom1 = 1.02, 1.02 + 0.03 * s
        step = DRIFT_RATE * T * vw * (0.5 + s)
        ang = rng.next()
        if subjects is not None and subjects.faces:
            ang = math.atan2(focus[1] - base[1], focus[0] - base[0])
        end = (base[0] + step * math.cos(ang), base[1] + step * math.sin(ang))
        if not contain:
            m.centre0 = _clamp_centre(base, size, view, m.zoom0)
            m.centre1 = _clamp_centre(end, size, view, m.zoom1)
        else:
            m.centre1 = end
        return m
    return m


class _Phases:
    """Deterministic angles per shot (no global random state)."""

    def __init__(self, seed: int):
        self.x = (seed * 2654435761 + 12345) & 0xFFFFFFFF

    def next(self) -> float:
        self.x = (1103515245 * self.x + 12345) & 0x7FFFFFFF
        return self.x / 0x7FFFFFFF * 2 * math.pi
