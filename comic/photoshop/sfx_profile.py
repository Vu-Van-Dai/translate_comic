"""An SFX's look read as a stack of layer effects (Phase 2, 2026-11-18).

The operator asked for SFX whose replacement carries the original's full look:
a second (and third) outline, glow, drop shadow, gradients at any angle,
textured fills (docs/research/sfx-typography-2026-11-18.md). ``sfx_style``
looked for one ring of one colour around the letters and called anything past
it a glow; a white-then-black double outline -- the commonest loud manga SFX --
came out as one stroke.

Here the page is read the way the effects are built: as a function of the
distance from the letters. The letters' own ink is the *core*. Every pixel
around it is binned by its distance to the core (a distance transform), and
the colour of each 1-px ring makes a profile, outward:

    core | stroke 1 | stroke 2 | stroke 3 | glow (fading to the page) | page

Flat runs of one colour are strokes; a run that slides steadily from one
colour to the page's is a glow; a run that reaches much further on one side
than the other is a drop shadow. Inside the core, the colour is fitted with a
linear and a radial gradient; what neither explains is texture.

Then the reading is **checked by redrawing it** (the analysis-by-synthesis
idea of Shimoda et al., *De-rendering Stylized Texts*, ICCV 2021 -- method
only, their code is non-commercial): the stack is painted over the original
letters' own shape and compared with the page. The match is the profile's
``confidence``; a low one tells the caller to leave the look to the operator
rather than set it wrongly (photo-editing-craft's "measure before done").

Everything is a narrow measurement; nothing here decides what the letters say.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

RGB = tuple[int, int, int]

#: Colour difference (CIE76 ΔE) under which two ring colours are one band.
SAME = 13.0
#: A ring belongs to a band only when this share of its pixels is that colour.
COHERENT = 0.45
#: Colour difference from the page under which a ring *is* the page.
PAGE = 12.0
#: Most strokes read. Photoshop sets any number; three covers manga SFX.
MAX_STROKES = 3
#: Pixels sampled per ring to find its dominant colour.
MODE_SAMPLE = 160
#: Rings looked ahead past a page-coloured ring for a stroke that follows it.
LOOKAHEAD = 5
#: Sectors (directions) a ring is split into for the drop-shadow test.
SECTORS = 8
#: A side reaching this many px further than the opposite side is a shadow.
SHADOW_MIN = 3
#: A fill whose colour varies less than this (ΔE, 5th..95th percentile along
#: its main colour axis) is flat.
FLAT_SPREAD = 14.0
#: A gradient model must explain this share of the fill's variation.
GRADIENT_R2 = 0.55
#: What remains after the best model, above this (ΔE std), is texture.
TEXTURE_STD = 9.0
#: ... and at least this share of the fill must lie far off its colour.
TEXTURE_SHARE = 0.15


@dataclass
class Fill:
    """The letters' own fill.

    ``kind``: ``flat``; ``linear`` (``colour`` to ``colour2`` along ``angle``,
    degrees in image coordinates, 0 = left to right, 90 = top to bottom);
    ``radial`` (``colour`` at the centre to ``colour2`` outside); ``texture``
    (``colour`` is the main colour, ``colour2`` the minor one -- grain, brush
    specks, hatching).
    """

    kind: str
    colour: RGB
    colour2: RGB | None = None
    angle: float = 0.0
    spread: float = 0.0


@dataclass
class Stroke:
    colour: RGB
    #: This stroke's own width, px (not counting the strokes inside it).
    width: float


@dataclass
class Glow:
    colour: RGB
    #: How far the glow reaches past the last stroke, px.
    size: float
    #: The glow changes colour along the word: ``colour`` -> ``colour2`` along
    #: ``angle`` (example: 生遠, blue at the top, pink at the bottom).
    colour2: RGB | None = None
    angle: float = 0.0
    #: Share of ``size`` at full strength before the fade (Photoshop's Spread).
    spread: float = 0.0


@dataclass
class Shadow:
    colour: RGB
    #: Where the shadow lies from the letters, px (image coordinates).
    dx: float
    dy: float


@dataclass
class Profile:
    fill: Fill
    strokes: list[Stroke] = field(default_factory=list)
    glow: Glow | None = None
    shadow: Shadow | None = None
    page: RGB = (255, 255, 255)
    #: 0..1: how well the stack, redrawn over the original letters, matches.
    confidence: float = 0.0
    #: Mean ΔE of that redraw where it paints.
    error: float = 0.0
    #: Share of the visibly-not-page pixels around the letters it explains.
    coverage: float = 0.0
    notes: list[str] = field(default_factory=list)

    @property
    def outline(self) -> float:
        """Total width of the strokes, px."""
        return float(sum(s.width for s in self.strokes))


# --------------------------------------------------------------------------- colour

def to_lab(rgb: np.ndarray) -> np.ndarray:
    import cv2

    a = np.asarray(rgb, dtype=np.float32).reshape(-1, 1, 3) / 255.0
    return cv2.cvtColor(a, cv2.COLOR_RGB2LAB).reshape(np.shape(rgb)[:-1] + (3,))


def to_rgb(lab) -> RGB:
    import cv2

    a = np.asarray(lab, dtype=np.float32).reshape(1, 1, 3)
    out = cv2.cvtColor(a, cv2.COLOR_LAB2RGB).reshape(3)
    return tuple(int(round(v)) for v in np.clip(out * 255.0, 0, 255))


def delta(a, b) -> np.ndarray:
    return np.linalg.norm(np.asarray(a, np.float32) - np.asarray(b, np.float32), axis=-1)


def _median(lab: np.ndarray) -> np.ndarray:
    return np.median(lab.reshape(-1, 3), axis=0)


def _mode(lab: np.ndarray) -> tuple[np.ndarray, float]:
    """The ring's dominant colour and the share of pixels near it.

    The median of a ring that is half white outline and half black outline
    is a grey neither has. Take the median of the largest cluster instead:
    seed at the median, then at the pixel colour with most neighbours.
    """
    px = lab.reshape(-1, 3)
    if len(px) == 0:
        return np.zeros(3, np.float32), 0.0
    sample = px if len(px) <= MODE_SAMPLE else px[np.linspace(0, len(px) - 1, MODE_SAMPLE).astype(int)]
    d = np.linalg.norm(sample[:, None, :] - sample[None, :, :], axis=-1)
    seed = sample[int((d < SAME).sum(axis=1).argmax())]
    near = delta(px, seed) < SAME
    centre = np.median(px[near], axis=0) if near.any() else seed
    share = float((delta(px, centre) < SAME).mean())
    return centre, share


# --------------------------------------------------------------------------- geometry

def _distance(core: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Distance of every pixel to the core, and the outward direction (radians)."""
    import cv2

    outside = (~core).astype(np.uint8)
    dist = cv2.distanceTransform(outside, cv2.DIST_L2, 5)
    gy, gx = np.gradient(dist)
    return dist, np.arctan2(gy, gx)


def _reach(core: np.ndarray) -> int:
    """How far out to read: about half a letter's stroke height, 8..48 px."""
    import cv2

    n, _labels, stats, _c = cv2.connectedComponentsWithStats(core.astype(np.uint8), 8)
    heights = [stats[i, cv2.CC_STAT_HEIGHT] for i in range(1, n) if stats[i, cv2.CC_STAT_AREA] >= 20]
    h = float(np.median(heights)) if heights else float(core.shape[0])
    return int(np.clip(0.45 * h, 8, 48))


@dataclass
class _Ring:
    colour: np.ndarray
    share: float
    count: int


def _rings(lab, dist, where, reach) -> list[_Ring]:
    # One pass over the pixels, grouped by ring, instead of a mask per ring.
    sel = where & (dist > 0) & (dist <= reach)
    idx = np.ceil(dist[sel]).astype(np.int32)
    px = lab[sel]
    order = np.argsort(idx, kind="stable")
    idx, px = idx[order], px[order]
    bounds = np.searchsorted(idx, np.arange(1, reach + 2))
    out = []
    for r in range(reach):
        ring = px[bounds[r]:bounds[r + 1]]
        if len(ring) < 6:
            out.append(_Ring(np.zeros(3, np.float32), 0.0, 0))
            continue
        c, share = _mode(ring)
        out.append(_Ring(c, share, len(ring)))
    return out


# --------------------------------------------------------------------------- reading

@dataclass
class _Run:
    colour: np.ndarray
    width: float          # rings
    coherent: bool


def _on_segment(c, a, b, tol: float = SAME) -> bool:
    """Whether colour ``c`` lies between ``a`` and ``b`` (a blend of the two)."""
    ab = b - a
    n = float(np.dot(ab, ab))
    if n < 1e-6:
        return float(delta(c, a)) < tol
    t = float(np.clip(np.dot(c - a, ab) / n, 0, 1))
    return float(np.linalg.norm(c - (a + t * ab))) < tol


#: A glow has at least this many rings part-way between its colour and the page.
GLOW_STEPS = 3


def _fades(rings: list[_Ring], start: int, page: np.ndarray) -> float:
    """Length (rings) of a glow starting at ring ``start``, or 0 when it is not one.

    A glow slides from its colour to the page over several rings, each a bit
    further along; a stroke ends in a step of one or two rings. So: the rings
    from ``start`` must move steadily towards the page, stay near the line
    between the two colours, and at least ``GLOW_STEPS`` of them must lie
    part-way along it.
    """
    if start >= len(rings) or rings[start].count == 0:
        return 0.0
    first = rings[start].colour
    span = page - first
    norm = float(np.dot(span, span))
    if norm < (2 * PAGE) ** 2:
        return 0.0
    best_t, steps, length = 0.0, 0, 0
    for r in rings[start:]:
        if r.count == 0:
            break
        t = float(np.dot(r.colour - first, span) / norm)
        if t < best_t - 0.1 or not _on_segment(r.colour, first, page, 2 * SAME):
            break
        best_t = max(best_t, t)
        length += 1
        if 0.12 < t < 0.88:
            steps += 1
        if t >= 0.88:
            break
    return float(length) if steps >= GLOW_STEPS and best_t >= 0.5 else 0.0


def _split(rings: list[_Ring], runs: list["_Run"], page: np.ndarray) -> tuple[list["_Run"], tuple | None]:
    """The runs that are strokes, and the glow after them as (start ring, colour, size).

    The glow is looked for at each run boundary from the inside out; the
    first boundary where one starts ends the strokes.
    """
    pos = 0.0
    for k, run in enumerate(runs + [None]):
        start = int(round(pos))
        size = _fades(rings, start, page)
        if size:
            return runs[:k], (start, rings[start].colour, size)
        if run is None:
            break
        pos += run.width
    return runs, None


def _runs(rings: list[_Ring], inner: np.ndarray, page: np.ndarray) -> list[_Run]:
    """The rings from the core outward grouped into runs of one colour, until the page.

    Then the anti-aliased edges are taken out: a 1-ring run whose colour is a
    blend of its neighbours is the soft edge between them, not a stroke, and
    half of it goes to each side.
    """
    runs: list[_Run] = []
    for i, r in enumerate(rings):
        if r.count == 0:
            break
        if delta(r.colour, page) < PAGE:
            # The page's colour -- unless a stroke follows close behind: a
            # white outline on a white page, then a black outer line (噗).
            ahead = [q for q in rings[i + 1:i + 1 + LOOKAHEAD] if q.count]
            if not any(q.share >= COHERENT and delta(q.colour, page) >= 3 * PAGE for q in ahead):
                break
        if runs and runs[-1].coherent and r.share >= COHERENT and delta(r.colour, runs[-1].colour) < SAME:
            runs[-1].width += 1
            continue
        runs.append(_Run(r.colour.copy(), 1.0, r.share >= COHERENT))
    # Soft edges: one ring, a blend of what is either side of it.
    changed = True
    while changed:
        changed = False
        for k, run in enumerate(runs):
            if run.width > 1.5:
                continue
            a = runs[k - 1].colour if k > 0 else inner
            b = runs[k + 1].colour if k + 1 < len(runs) else page
            if _on_segment(run.colour, a, b):
                if k > 0:
                    runs[k - 1].width += run.width / 2
                if k + 1 < len(runs):
                    runs[k + 1].width += run.width / 2
                del runs[k]
                changed = True
                break
        # Neighbours of one colour again after an edge went: one run.
        for k in range(len(runs) - 1):
            if delta(runs[k].colour, runs[k + 1].colour) < SAME:
                runs[k].width += runs[k + 1].width
                del runs[k + 1]
                changed = True
                break
    return runs


def _gradient(lab: np.ndarray, ys: np.ndarray, xs: np.ndarray, hue_only: bool = False) -> dict:
    """Fit a colour gradient to pixels: flat, linear, radial or texture.

    ``hue_only`` fits the colour's hue and saturation and ignores its
    lightness -- for a glow, whose lightness falls with the distance from the
    letters and would otherwise hide a change of hue along the word.
    """
    px = lab.reshape(-1, 3)
    centre = np.median(px, axis=0)
    if len(px) < 40:
        return {"kind": "flat", "colour": centre}
    dev = px - px.mean(axis=0)
    if hue_only:
        dev = dev * np.array([0.0, 1.0, 1.0], np.float32)
    _u, _s, vt = np.linalg.svd(dev, full_matrices=False)
    axis = vt[0]
    s = dev @ axis
    lo, hi = np.percentile(s, [5, 95])
    spread = float(hi - lo)
    resid_flat = float(np.std(delta(px, centre)))
    if spread < FLAT_SPREAD:
        return {"kind": "flat", "colour": centre, "spread": spread}

    xc, yc = xs.mean(), ys.mean()
    models = {}
    a = np.column_stack([xs - xc, ys - yc, np.ones_like(xs)]).astype(np.float64)
    coef, *_ = np.linalg.lstsq(a, s, rcond=None)
    fit = a @ coef
    models["linear"] = (1 - np.var(s - fit) / max(np.var(s), 1e-6), fit, coef)
    rad = np.hypot(xs - xc, ys - yc)
    a2 = np.column_stack([rad, np.ones_like(rad)]).astype(np.float64)
    coef2, *_ = np.linalg.lstsq(a2, s, rcond=None)
    fit2 = a2 @ coef2
    models["radial"] = (1 - np.var(s - fit2) / max(np.var(s), 1e-6), fit2, coef2)
    kind, (r2, fit, coef) = max(models.items(), key=lambda kv: kv[1][0])

    if r2 >= GRADIENT_R2:
        low, high = fit <= np.percentile(fit, 15), fit >= np.percentile(fit, 85)
        c1, c2 = np.median(px[low], axis=0), np.median(px[high], axis=0)
        if kind == "linear":
            angle = float(np.degrees(np.arctan2(coef[1], coef[0])))
        else:
            angle = 0.0
            if coef[0] < 0:          # brighter... at the centre: c2 is the centre
                c1, c2 = c2, c1
        resid = s - fit
        if float(np.std(resid)) <= TEXTURE_STD or r2 >= 0.8:
            return {"kind": kind, "colour": c1, "colour2": c2, "angle": angle, "spread": spread}
    # Neither model explains it: grain, specks, hatching -- when enough of
    # the fill is off its colour. A few stray pixels (the anti-aliased edge
    # of a thin stroke, a speck of the outline caught inside) leave a solid
    # fill solid: on the SFX bench solid black letters had at most 9% of
    # their fill far off it, hatching 23%.
    far = delta(px, centre) > 2 * SAME
    if resid_flat > TEXTURE_STD * 0.6 and far.mean() >= TEXTURE_SHARE:
        minor = np.median(px[far], axis=0) if far.sum() >= 10 else None
        return {"kind": "texture", "colour": centre, "colour2": minor, "spread": spread}
    return {"kind": "flat", "colour": centre, "spread": spread}


def read(image: np.ndarray, core: np.ndarray, zone: np.ndarray | None = None,
         reach: int | None = None, outline: RGB | None = None) -> Profile:
    """The SFX's look, from the page ``image`` (RGB) and its letters' ink ``core``.

    ``zone``, when given, limits what counts as this SFX's surroundings (the
    area the effects may reach -- keeps neighbouring art out). Distances are
    page pixels.

    ``outline``: the outline colour the letter finder saw (``sfx.measure``),
    if any. An outline the colour of the page draws nothing on it, so the
    rings cannot see it -- but it is there wherever the word crosses art, and
    a letterer keeps it. When the rings find no stroke and ``outline`` is the
    page's colour, it is added (``_hidden_stroke``).
    """
    core = core.astype(bool)
    if core.sum() < 30:
        return Profile(fill=Fill("flat", (0, 0, 0)), notes=["too little lettering to read"])
    reach = reach or _reach(core)
    ys, xs = np.nonzero(core)
    pad = reach + 8
    y0, y1 = max(0, ys.min() - pad), min(core.shape[0], ys.max() + pad + 1)
    x0, x1 = max(0, xs.min() - pad), min(core.shape[1], xs.max() + pad + 1)
    img = image[y0:y1, x0:x1, :3]
    c = core[y0:y1, x0:x1]
    z = zone[y0:y1, x0:x1].astype(bool) if zone is not None else np.ones_like(c)
    lab = to_lab(img)
    dist, direction = _distance(c)

    # The page: what lies past the reach.
    far = z & (dist > reach) & (dist <= reach + 6)
    page = _mode(lab[far])[0] if far.sum() >= 20 else _median(lab[z & (dist > reach * 0.7)])

    # --- fill: the core, less its anti-aliased rim
    import cv2

    inner = cv2.erode(c.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    if inner.sum() < 40:
        inner = c
    fy, fx = np.nonzero(inner)
    g = _gradient(lab[inner], fy.astype(np.float64), fx.astype(np.float64))
    fill = Fill(g["kind"], to_rgb(g["colour"]),
                to_rgb(g["colour2"]) if g.get("colour2") is not None else None,
                float(g.get("angle", 0.0)), float(g.get("spread", 0.0)))

    # --- shadow: a side reaching much further than its opposite
    sector = ((direction + np.pi) / (2 * np.pi) * SECTORS).astype(int) % SECTORS
    shadow = None
    extents = []
    for s in range(SECTORS):
        rs = _rings(lab, dist, z & (sector == s), reach)
        extents.append(sum(r.width for r in _runs(rs, g["colour"], page)))
    ext = np.array(extents, dtype=np.float64)
    keep = np.ones(SECTORS, bool)
    if ext.max() - ext.min() >= SHADOW_MIN:
        angles = (np.arange(SECTORS) + 0.5) / SECTORS * 2 * np.pi - np.pi
        extra = ext - ext.min()
        vx, vy = float((extra * np.cos(angles)).sum()), float((extra * np.sin(angles)).sum())
        # A shadow pushes one half-plane out; a long tail or a neighbour shows
        # up as a single sector and is not a shadow.
        wide = extra >= 0.5 * extra.max()
        if np.hypot(vx, vy) > 0.45 * extra.sum() and 2 <= wide.sum() <= SECTORS // 2 + 1:
            # A shadow thrown d px towards theta adds about d*cos(phi - theta)
            # on every side phi that faces it: fit that, finer than a sector.
            best = None
            for deg in range(0, 360, 3):
                th = np.radians(deg)
                shape = np.clip(np.cos(angles - th), 0, None)
                dd = float((extra * shape).sum() / max((shape * shape).sum(), 1e-6))
                err = float(((extra - dd * shape) ** 2).sum())
                if best is None or err < best[0]:
                    best = (err, th, dd)
            _err, theta, d = best
            keep = ~wide
            sel = z & wide[sector] & (dist > ext.min()) & (dist <= ext.max())
            if sel.sum() >= 10:
                col, _share = _mode(lab[sel])
                shadow = Shadow(to_rgb(col), d * float(np.cos(theta)), d * float(np.sin(theta)))

    # --- strokes and glow, from the sides the shadow does not reach
    where = z & keep[sector]
    busy = _page_share(lab, far, page) < BUSY_SHARE
    if busy:
        # Over artwork there is no one page colour: read each part of the
        # word against its own surroundings and take what most parts agree on.
        shadow = None
        strokes, glow = _local(lab, dist, where, reach, g["colour"], c, page)
    else:
        strokes, glow = _assemble(lab, dist, where, reach, g["colour"], page)

    strokes, glow = _fold(strokes, glow)
    if outline is not None and not strokes and glow is None:
        hidden = _hidden_stroke(lab, dist, z, reach, page, outline, g["colour"])
        if hidden is not None:
            strokes = [hidden]
    prof = Profile(fill=fill, strokes=strokes, glow=glow, shadow=shadow, page=to_rgb(page))
    if busy:
        prof.notes.append("busy background: read part by part")
    _check(prof, lab, c, dist, z, page, busy, reach)
    return prof


def _hidden_stroke(lab, dist, zone, reach, page, outline, ink) -> Stroke | None:
    """An outline the colour of the page (white around black letters on white).

    Its width is the clearance the art keeps from the letters: the art comes
    no nearer than the outline's edge (the 5th percentile of the distances at
    which non-page pixels start). With no art within reach the width is a
    tenth of the letters' height, the usual weight. None when ``outline`` is
    not the page's colour (a visible outline the rings would have found) or
    is the ink's own.
    """
    o = to_lab(np.array([[outline]], np.float32))[0, 0]
    if float(delta(o, page)) > 2 * PAGE or float(delta(o, ink)) <= 2 * PAGE:
        return None
    art = zone & (delta(lab, page) > 2 * PAGE) & (dist > 1.5) & (dist <= reach)
    height = reach / 0.45
    if art.sum() >= 10:
        width = float(np.percentile(dist[art], 5)) - 0.5
    else:
        width = 0.1 * height
    return Stroke(to_rgb(o), float(np.clip(round(width * 2) / 2, 2.0, 0.6 * reach)))


#: Share of the surroundings that must be the page's one colour for a single
#: page colour to be trusted; below it the background is artwork.
BUSY_SHARE = 0.8
#: Tiles across the word, at most, for the part-by-part reading.
TILES = 4


def _fold(strokes: list[Stroke], glow: Glow | None) -> tuple[list[Stroke], Glow | None]:
    """A glow's solid inner part, read as a stroke of its colour, goes back into it.

    Photoshop's glow has a Spread: full strength for part of its size, then
    the fade. Read ring by ring that is a band of the glow's colour followed
    by a fade -- a stroke and a glow -- and setting both doubles the glow.
    """
    if glow is None:
        return strokes, glow
    tones = [to_lab(np.array([[glow.colour]], np.float32))[0, 0]]
    if glow.colour2 is not None:
        tones.append(to_lab(np.array([[glow.colour2]], np.float32))[0, 0])
    while strokes:
        last = to_lab(np.array([[strokes[-1].colour]], np.float32))[0, 0]
        if min(float(delta(last, t)) for t in tones) >= 3 * SAME:
            break
        width = strokes.pop().width
        glow.spread = (glow.spread * glow.size + width) / (glow.size + width)
        glow.size = round(glow.size + width, 1)
    return strokes, glow


def _page_share(lab, far, page) -> float:
    if far.sum() < 20:
        return 1.0
    return float((delta(lab[far], page) < SAME).mean())


def _assemble(lab, dist, where, reach, inner, page) -> tuple[list[Stroke], Glow | None]:
    """Strokes and glow from one pooled set of rings, against one page colour."""
    rings = _rings(lab, dist, where, reach)
    runs = _runs(rings, inner, page)
    solid, found = _split(rings, runs, page)
    strokes = [Stroke(to_rgb(r.colour), round(r.width, 1)) for r in solid[:MAX_STROKES]]
    glow = None
    if found is not None:
        start, colour, size = found
        # The fade goes on below the page threshold: a little past the last ring.
        glow = Glow(to_rgb(colour), round(size * 1.25, 1))
        # Its strongest part only: further out it is mostly the page.
        band = where & (dist > start) & (dist <= start + max(2.0, size * 0.2))
        if band.sum() >= 60:
            gy, gx = np.nonzero(band)
            gg = _gradient(lab[band], gy.astype(np.float64), gx.astype(np.float64), hue_only=True)
            if gg["kind"] == "linear":
                glow.colour, glow.colour2 = to_rgb(gg["colour"]), to_rgb(gg["colour2"])
                glow.angle = gg["angle"]
    return strokes, glow


def _local(lab, dist, where, reach, inner, core, page) -> tuple[list[Stroke], Glow | None]:
    """Strokes and glow read tile by tile, each against its own surroundings.

    The answer is what the tiles agree on (weighted by how much of the
    letters' surroundings each holds). A glow whose colour differs from tile
    to tile is a glow that changes colour along the word: fitted as a linear
    gradient over the tiles' centres.
    """
    ys, xs = np.nonzero(core)
    h, w = core.shape
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    ny = int(np.clip(round((y1 - y0) / max(2 * reach, 1)), 1, TILES))
    nx = int(np.clip(round((x1 - x0) / max(2 * reach, 1)), 1, TILES))
    yb = np.linspace(y0, y1, ny + 1).astype(int)
    xb = np.linspace(x0, x1, nx + 1).astype(int)
    # Tiles reach past the word to its surroundings at the edges.
    yb[0], yb[-1], xb[0], xb[-1] = 0, h, 0, w
    results = []
    for i in range(ny):
        for j in range(nx):
            tile = np.zeros_like(core)
            tile[yb[i]:yb[i + 1], xb[j]:xb[j + 1]] = True
            sel = where & tile
            far_t = sel & (dist > reach * 0.75) & (dist <= reach + 6)
            if far_t.sum() < 15 or (sel & (dist <= reach)).sum() < 40:
                continue
            page_t = _mode(lab[far_t])[0]
            rings = _rings(lab, dist, sel, reach)
            runs = _runs(rings, inner, page_t)
            solid, found = _split(rings, runs, page_t)
            results.append({
                "weight": float((sel & (dist <= reach)).sum()),
                "centre": ((xb[j] + xb[j + 1]) / 2, (yb[i] + yb[i + 1]) / 2),
                "page": page_t,
                "strokes": [(r.colour, r.width) for r in solid[:MAX_STROKES]],
                "glow": None if found is None else (found[1], found[2]),
            })
    if not results:
        return [], None
    total = sum(r["weight"] for r in results)
    # A tile cannot see a stroke the colour of its own surroundings (a white
    # outline where the word crosses white paper): it does not vote for
    # "fewer strokes" against tiles that do see one.
    seen = [c for r in results for c, _w in r["strokes"]]
    voters = [r for r in results
              if r["strokes"] or not any(delta(r["page"], c) < 2 * PAGE for c in seen)]
    counts: dict[int, float] = {}
    for r in voters or results:
        counts[len(r["strokes"])] = counts.get(len(r["strokes"]), 0.0) + r["weight"]
    k = max(counts.items(), key=lambda kv: kv[1])[0]
    agree = [r for r in results if len(r["strokes"]) == k]
    strokes = []
    for n in range(k):
        cols = np.array([r["strokes"][n][0] for r in agree])
        widths = [r["strokes"][n][1] for r in agree]
        strokes.append(Stroke(to_rgb(np.median(cols, axis=0)), round(float(np.median(widths)), 1)))
    glow = None
    lit = [r for r in results if r["glow"] is not None]
    if sum(r["weight"] for r in lit) >= 0.5 * total:
        size = float(np.median([r["glow"][1] for r in lit])) * 1.25
        cols = np.array([r["glow"][0] for r in lit])
        glow = Glow(to_rgb(np.median(cols, axis=0)), round(size, 1))
        if len(lit) >= 2:
            pts = np.array([r["centre"] for r in lit], np.float64)
            dev = cols - cols.mean(axis=0)
            axis = np.linalg.svd(dev * np.array([0, 1, 1]), full_matrices=False)[2][0]
            s = dev @ axis
            if float(s.max() - s.min()) >= FLAT_SPREAD:
                a = np.column_stack([pts[:, 0] - pts[:, 0].mean(), pts[:, 1] - pts[:, 1].mean(),
                                     np.ones(len(pts))])
                coef, *_ = np.linalg.lstsq(a, s, rcond=None)
                lo, hi = int(np.argmin(a @ coef)), int(np.argmax(a @ coef))
                glow.colour, glow.colour2 = to_rgb(cols[lo]), to_rgb(cols[hi])
                glow.angle = float(np.degrees(np.arctan2(coef[1], coef[0])))
    return strokes, glow


# --------------------------------------------------------------------------- check

def render(prof: Profile, core: np.ndarray, dist: np.ndarray | None = None,
           page: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Paint the profile over ``core``: (Lab image, alpha 0..1 of the effects).

    The redraw used to check a reading; ``page`` (Lab) shows through where the
    effects do not reach.
    """
    if dist is None:
        dist, _ = _distance(core)
    h, w = core.shape
    pl = page if page is not None else to_lab(np.array([[prof.page]]))[0, 0]
    out = np.empty((h, w, 3), np.float32)
    out[:] = pl
    alpha = np.zeros((h, w), np.float32)

    def lab_of(c):
        return to_lab(np.array([[c]], dtype=np.float32))[0, 0]

    edge = prof.outline
    if prof.glow is not None:
        gl = prof.glow
        t = np.clip((dist - edge) / max(gl.size, 1.0), 0, 1)
        s = min(gl.spread, 0.95)
        a = np.where(t <= s, 1.0, (1 - (t - s) / (1 - s)) ** 1.5) * (dist > edge)
        gc = np.broadcast_to(lab_of(gl.colour), (h, w, 3))
        if gl.colour2 is not None:
            # Colour along the word: project every pixel on the glow's direction.
            yy, xx = np.mgrid[0:h, 0:w]
            u = np.cos(np.radians(gl.angle)) * xx + np.sin(np.radians(gl.angle)) * yy
            lit = a > 0
            lo, hi = (np.percentile(u[lit], [5, 95]) if lit.any() else (0.0, 1.0))
            k = np.clip((u - lo) / max(hi - lo, 1e-6), 0, 1)[..., None]
            gc = lab_of(gl.colour) * (1 - k) + lab_of(gl.colour2) * k
        out = out * (1 - a[..., None]) + gc * a[..., None]
        alpha = np.maximum(alpha, a)
    if prof.shadow is not None:
        import cv2

        m = np.float32([[1, 0, prof.shadow.dx], [0, 1, prof.shadow.dy]])
        body = (dist <= edge).astype(np.uint8)
        moved = cv2.warpAffine(body, m, (w, h)) > 0
        sh = moved & (dist > edge)
        out[sh] = lab_of(prof.shadow.colour)
        alpha[sh] = 1.0
    r = 0.0
    for s in prof.strokes:
        ring = (dist > r) & (dist <= r + s.width)
        out[ring] = lab_of(s.colour)
        alpha[ring] = 1.0
        r += s.width
    out[core] = lab_of(prof.fill.colour)
    if prof.fill.kind in ("linear", "radial") and prof.fill.colour2 is not None:
        ys, xs = np.nonzero(core)
        if prof.fill.kind == "linear":
            u = np.cos(np.radians(prof.fill.angle)) * xs + np.sin(np.radians(prof.fill.angle)) * ys
        else:
            u = -np.hypot(xs - xs.mean(), ys - ys.mean())
        lo, hi = np.percentile(u, [5, 95])
        t = np.clip((u - lo) / max(hi - lo, 1e-6), 0, 1)[:, None]
        out[ys, xs] = lab_of(prof.fill.colour) * (1 - t) + lab_of(prof.fill.colour2) * t
    alpha[core] = 1.0
    return out, alpha


def _check(prof: Profile, lab, core, dist, zone, page, busy: bool = False,
           reach: int | None = None) -> None:
    # Over artwork the glow is drawn over the page as it is, not over one colour.
    model, alpha = render(prof, core, dist, lab if busy else page)
    painted = (alpha >= 0.5) & zone
    if busy and prof.glow is not None:
        painted &= dist <= prof.outline
    # Skip the 1-px edges, where anti-aliasing mixes two bands.
    edges = np.zeros_like(core)
    r = 0.0
    for s in [0.0] + [st.width for st in prof.strokes]:
        r += s
        edges |= (np.abs(dist - r) <= 1.0) & (dist > 0)
    import cv2

    edges |= core & (cv2.erode(core.astype(np.uint8), np.ones((3, 3), np.uint8)) == 0)
    judged = painted & ~edges
    if prof.fill.kind == "texture":
        judged &= ~core          # a texture is not redrawn pixel for pixel
    if judged.sum() < 20:
        prof.confidence, prof.error = 0.0, 99.0
        prof.notes.append("nothing to check against")
        return
    err = delta(model[judged], lab[judged])
    prof.error = float(np.mean(err))
    fit = float(np.mean(err < 15))
    # Visible lettering the profile does not paint: an effect missed.
    # Over a plain page, everything visible within the reading's reach must be
    # explained; over artwork only what the profile claims can be judged.
    near = (dist <= reach) if (reach and not busy) else         (dist <= max(prof.outline + 2, 3) + (prof.glow.size if prof.glow else 0))
    visible = zone & (delta(lab, page) > 2 * PAGE) & near
    shown = visible & (alpha >= 0.3)
    prof.coverage = float(shown.sum() / max(visible.sum(), 1))
    prof.confidence = round(min(fit, prof.coverage), 3)
