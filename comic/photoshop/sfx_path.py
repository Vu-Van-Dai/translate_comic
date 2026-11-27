"""Where an SFX's letters run: a curve through the original's letters (Phase 4, 2026-11-19).

The operator's example 嗄啊啊啊…: the letters ride an S-shaped ribbon, each
turned along it and growing as the sound swells. A straight text layer --
scaled to the footprint and turned by one angle -- cannot follow that.

Here the original's letters are found one by one (connected pieces of the
fill, a letter's own parts joined), put in reading order, and a smooth curve
is fitted through their centres. Along it go the letters' heights. The build
script then lays the Vietnamese letters along that curve, one editable text
layer each, turned to the curve and sized to the original at that point,
spaced by their own widths (``driver.addSfxOnPath``); the effect stack sits on
the group, so overlapping letters share one outline as drawn ones do.

A word whose letters stand on a straight line at one size keeps the single
text layer: this is only for words that really bend, step or swell.
Pear (k-omiq/Pear, MIT) lays SFX the same way -- groups on paths walked by arc
length -- and is the reference for the approach; the code here is our own.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

#: A word bends when a letter's centre sits this far (in letter heights) off
#: the straight line through them all ...
BEND = 0.45
#: ... or its letters turn by this many degrees from first to last ...
TURN = 20.0
#: ... or its biggest letter is this many times its smallest.
SWELL = 1.4
#: Fewest letters a curve is fitted through.
MIN_LETTERS = 4
#: One word: neighbouring letters at most this many letter heights apart ...
STEP = 1.8
#: ... no step this many times the usual one (a jump to another line or word) ...
JUMP = 2.2
#: ... and no turn sharper than this between steps (degrees).
KINK = 60.0
#: A piece this many letter heights long and mostly empty is a line, not a letter.
LINE = 3.0
#: Mean distance (letter heights) the curve may pass from the letters.
FIT = 0.3
#: Points the curve is sampled at for the build script.
SAMPLES = 40


@dataclass
class Cell:
    """One original letter: centre, height, width (page px), angle (degrees)."""

    x: float
    y: float
    h: float
    w: float
    angle: float = 0.0


def cells(core: np.ndarray, join: float | None = None) -> list[Cell]:
    """The original's letters, one cell each.

    A letter's own parts (the dot of an i, the strokes of 啊) are joined by a
    closing about a fifth of a letter's height wide; letters that touch stay
    one cell, which only means one centre on the curve for both.
    """
    import cv2

    core = core.astype(np.uint8)
    n, labels, stats, _c = cv2.connectedComponentsWithStats(core, 8)
    heights = [stats[i, cv2.CC_STAT_HEIGHT] for i in range(1, n) if stats[i, cv2.CC_STAT_AREA] >= 12]
    if not heights:
        return []
    h = float(np.median(heights))
    k = int(max(1, round(join if join is not None else 0.2 * h)))
    joined = cv2.morphologyEx(core, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1)))
    n, labels, stats, _c = cv2.connectedComponentsWithStats(joined, 8)
    out = []
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] < max(12, 0.04 * h * h):
            continue
        bw, bh = stats[i, cv2.CC_STAT_WIDTH], stats[i, cv2.CC_STAT_HEIGHT]
        # A long thin line (a balloon's or ribbon's outline, a speed line) is
        # not a letter: letters are compact.
        if max(bw, bh) > LINE * h and stats[i, cv2.CC_STAT_AREA] < 0.15 * bw * bh:
            continue
        ys, xs = np.nonzero((labels == i) & (core > 0))
        if len(xs) < 6:
            continue
        rect = cv2.minAreaRect(np.column_stack([xs, ys]).astype(np.float32))
        (cx, cy), (rw, rh), ang = rect
        out.append(Cell(float(xs.mean()), float(ys.mean()), float(ys.max() - ys.min() + 1),
                        float(xs.max() - xs.min() + 1), float(ang)))
    return out


def order(cs: list[Cell]) -> list[Cell]:
    """Reading order along the word: from one end, always to the nearest next letter.

    The end is the first letter along the word's main direction (left for a
    word that runs across, top for one that runs down): sorting by that
    direction alone scrambles a word that bends back on itself.
    """
    if len(cs) < 3:
        pts = np.array([[c.x, c.y] for c in cs])
        if len(cs) == 2 and abs(pts[1, 0] - pts[0, 0]) < abs(pts[1, 1] - pts[0, 1]):
            return sorted(cs, key=lambda c: c.y)
        return sorted(cs, key=lambda c: c.x)
    pts = np.array([[c.x, c.y] for c in cs])
    dev = pts - pts.mean(axis=0)
    axis = np.linalg.svd(dev, full_matrices=False)[2][0]
    # Across: left to right. Down: top to bottom.
    if abs(axis[0]) >= abs(axis[1]):
        axis = axis if axis[0] > 0 else -axis
    else:
        axis = axis if axis[1] > 0 else -axis
    left = list(range(len(cs)))
    cur = int(np.argmin(dev @ axis))
    chain = [cur]
    left.remove(cur)
    while left:
        d = np.hypot(pts[left, 0] - pts[cur, 0], pts[left, 1] - pts[cur, 1])
        cur = left[int(np.argmin(d))]
        chain.append(cur)
        left.remove(cur)
    return [cs[i] for i in chain]


def letters_of(cs: list[Cell]) -> list[Cell]:
    """The full-size letters: marks ("!", "~", "-", a dot) say nothing about
    the word's line or size, and a curve through them wobbles."""
    if not cs:
        return []
    med = float(np.median([c.h for c in cs]))
    return [c for c in cs if c.h >= 0.5 * med]


def one_word(cs: list[Cell]) -> bool:
    """Whether the ordered letters are one word on one line.

    A caption of three lines, two separate "TAP"s, a letter and the burst
    marks beside it are not: chained together they make a zigzag that no
    letterer would set along. One word has letters close together (a step of
    at most ``STEP`` letter heights) and evenly spaced (no step over ``JUMP``
    times the usual one), and turns smoothly (no step turning more than
    ``KINK`` degrees from the one before).
    """
    pts = np.array([[c.x, c.y] for c in cs])
    h = float(np.median([c.h for c in cs]))
    steps = np.hypot(*np.diff(pts, axis=0).T)
    if len(steps) == 0 or np.median(steps) > STEP * h or steps.max() > JUMP * max(np.median(steps), 0.5 * h):
        return False
    seg = np.diff(pts, axis=0)
    ang = np.degrees(np.arctan2(seg[:, 1], seg[:, 0]))
    turns = np.abs((np.diff(ang) + 180) % 360 - 180)
    return not (len(turns) and turns.max() > KINK)


def bends(cs: list[Cell]) -> bool:
    """Whether the letters (in reading order) need a curve: off a line, turning, or swelling."""
    cs = letters_of(cs)
    if len(cs) < MIN_LETTERS or not one_word(cs):
        return False
    pts = np.array([[c.x, c.y] for c in cs])
    hs = np.array([c.h for c in cs])
    dev = pts - pts.mean(axis=0)
    _u, _s, vt = np.linalg.svd(dev, full_matrices=False)
    off = np.abs(dev @ vt[1])
    if off.max() > BEND * float(np.median(hs)):
        return True
    # A swell grows (or shrinks) along the word, not one big letter in the middle.
    if hs.max() > SWELL * hs.min() and abs(np.corrcoef(np.arange(len(hs)), hs)[0, 1]) >= 0.6:
        return True
    seg = np.diff(pts, axis=0)
    ang = np.degrees(np.arctan2(seg[:, 1], seg[:, 0]))
    turn = abs((ang[-1] - ang[0] + 180) % 360 - 180)
    return len(seg) >= 2 and turn > TURN


def fit(cs: list[Cell]) -> dict | None:
    """The curve the letters run along, as the build script takes it.

    ``points`` (page px) from the first letter's leading edge to the last
    letter's trailing edge, ``heights`` the original letters' height at each
    point, ``length`` the curve's length. None when the letters stand straight
    at one size (one plain text layer does).
    """
    cs = letters_of(order(cs))
    if not bends(cs):
        return None
    from scipy.interpolate import splev, splprep

    pts = np.array([[c.x, c.y] for c in cs], np.float64)
    hs = np.array([c.h for c in cs], np.float64)
    ws = np.array([c.w for c in cs], np.float64)
    # Parameter: distance along the letters.
    t = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(pts, axis=0).T))])
    if t[-1] <= 0:
        return None
    t = t / t[-1]
    k = min(3, len(cs) - 1)
    smooth = len(cs) * (0.15 * float(np.median(hs))) ** 2
    try:
        tck, _u = splprep([pts[:, 0], pts[:, 1]], u=t, k=k, s=smooth)
    except Exception:  # noqa: BLE001 - degenerate letter positions
        return None
    # The curve must pass close to the letters it was fitted through.
    fx, fy = splev(t, tck)
    if float(np.mean(np.hypot(fx - pts[:, 0], fy - pts[:, 1]))) > FIT * float(np.median(hs)):
        return None
    u = np.linspace(0, 1, SAMPLES)
    x, y = splev(u, tck)
    dx, dy = splev([0.0, 1.0], tck, der=1)
    # Run on past the end letters' centres by half their own width.
    def ext(px, py, vx, vy, d):
        n = float(np.hypot(vx, vy)) or 1.0
        return px + vx / n * d, py + vy / n * d
    x0, y0 = ext(x[0], y[0], -dx[0], -dy[0], ws[0] / 2)
    x1, y1 = ext(x[-1], y[-1], dx[1], dy[1], ws[-1] / 2)
    xs = np.concatenate([[x0], x, [x1]])
    ys = np.concatenate([[y0], y, [y1]])
    heights = np.interp(np.concatenate([[0.0], u, [1.0]]), t, hs)
    # A light smoothing of the heights: one tall letter is not a swell.
    if len(heights) >= 5:
        heights = np.convolve(np.pad(heights, 2, mode="edge"), np.ones(5) / 5, mode="valid")
    length = float(np.hypot(np.diff(xs), np.diff(ys)).sum())
    return {
        "points": [[round(float(a), 1), round(float(b), 1)] for a, b in zip(xs, ys)],
        "heights": [round(float(h), 1) for h in heights],
        "length": round(length, 1),
        "letters": len(cs),
    }


def path_of(core: np.ndarray) -> dict | None:
    """The curve for an SFX's fill ``core``, or None when it stands straight."""
    cs = cells(core)
    if len(cs) < MIN_LETTERS:
        return None
    return fit(cs)
