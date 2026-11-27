"""SFX effect reading (comic/photoshop/sfx_profile.py), on SFX drawn with known effects."""

from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from comic.photoshop import sfx_profile as sp

FONT = Path(__file__).resolve().parents[1] / "assets" / "fonts" / "Anton-Regular.ttf"
pytestmark = pytest.mark.skipif(not FONT.exists(), reason="needs the Anton font")


def _core(text="BAM", size=120, w=520, h=260):
    im = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(str(FONT), size)
    bb = d.textbbox((0, 0), text, font=f)
    d.text(((w - (bb[2] - bb[0])) / 2 - bb[0], (h - (bb[3] - bb[1])) / 2 - bb[1]), text, font=f, fill=255)
    return np.array(im) > 127


def _draw(core, page=(240, 240, 240), fill=(30, 30, 30), fill2=None, fill_angle=90.0,
          strokes=(), glow=None, shadow=None):
    """Paint a word the way Photoshop's effects would: glow, shadow, strokes, fill."""
    h, w = core.shape
    dist = cv2.distanceTransform((~core).astype(np.uint8), cv2.DIST_L2, 5)
    img = np.empty((h, w, 3), np.float32)
    img[:] = page
    edge = sum(s[1] for s in strokes)
    if glow:
        t = np.clip((dist - edge) / glow[1], 0, 1)
        a = ((1 - t) ** 1.5 * (dist > edge))[..., None]
        col = np.array(glow[0], np.float32)
        if len(glow) > 2:                      # colour changing top -> bottom
            v = np.arange(h)[:, None, None] / h
            col = col * (1 - v) + np.array(glow[2], np.float32) * v
        img = img * (1 - a) + col * a
    if shadow:
        body = (dist <= edge).astype(np.uint8)
        moved = cv2.warpAffine(body, np.float32([[1, 0, shadow[1]], [0, 1, shadow[2]]]), (w, h)) > 0
        img[moved & (dist > edge)] = shadow[0]
    r = 0
    for col, wd in strokes:
        img[(dist > r) & (dist <= r + wd)] = col
        r += wd
    ys, xs = np.nonzero(core)
    if fill2:
        u = np.cos(np.radians(fill_angle)) * xs + np.sin(np.radians(fill_angle)) * ys
        t = ((u - u.min()) / (u.max() - u.min()))[:, None]
        img[ys, xs] = np.array(fill, np.float32) * (1 - t) + np.array(fill2, np.float32) * t
    else:
        img[core] = fill
    return np.clip(cv2.GaussianBlur(img, (3, 3), 0.6), 0, 255).astype(np.uint8)


def _close(a, b, tol=40):
    return sum(abs(int(x) - int(y)) for x, y in zip(a, b)) <= tol


@pytest.fixture(scope="module")
def core():
    return _core()


def test_a_white_then_black_double_outline_is_two_strokes_not_a_stroke_and_a_glow(core):
    # The commonest loud manga SFX; the old ring reader set it as one stroke.
    img = _draw(core, fill=(30, 60, 200), strokes=[((255, 255, 255), 6), ((10, 10, 10), 3)])
    p = sp.read(img, core)
    assert len(p.strokes) == 2 and p.glow is None and p.shadow is None
    assert _close(p.strokes[0].colour, (255, 255, 255)) and abs(p.strokes[0].width - 6) <= 1.5
    assert _close(p.strokes[1].colour, (10, 10, 10)) and abs(p.strokes[1].width - 3) <= 1.5
    assert _close(p.fill.colour, (30, 60, 200)) and p.fill.kind == "flat"
    assert p.confidence >= 0.9


def test_plain_letters_have_no_effects(core):
    p = sp.read(_draw(core, fill=(20, 20, 20)), core)
    assert not p.strokes and p.glow is None and p.shadow is None
    assert p.confidence >= 0.9


def test_a_glow_is_a_glow_not_a_stack_of_thin_strokes(core):
    p = sp.read(_draw(core, page=(30, 30, 40), fill=(255, 255, 255), glow=((120, 160, 255), 14)), core)
    assert not p.strokes and p.glow is not None
    assert _close(p.glow.colour, (120, 160, 255), 60) and 9 <= p.glow.size <= 20


def test_a_glow_that_changes_colour_along_the_word_gets_both_colours(core):
    # 生遠: blue at the top, pink at the bottom.
    img = _draw(core, page=(40, 40, 50), fill=(250, 250, 250), glow=((90, 150, 255), 16, (220, 90, 200)))
    p = sp.read(img, core)
    assert p.glow is not None and p.glow.colour2 is not None
    top, bottom = (p.glow.colour, p.glow.colour2) if np.sin(np.radians(p.glow.angle)) > 0 \
        else (p.glow.colour2, p.glow.colour)
    assert top[2] - top[0] > bottom[2] - bottom[0] + 20   # bluer on top, pinker below


def test_a_drop_shadow_is_found_with_its_direction(core):
    img = _draw(core, fill=(255, 210, 0), strokes=[((20, 20, 20), 3)], shadow=((20, 20, 20), 7, 6))
    p = sp.read(img, core)
    assert p.shadow is not None and len(p.strokes) == 1
    assert p.shadow.dx > 3 and p.shadow.dy > 3                # down and to the right
    assert abs(np.hypot(p.shadow.dx, p.shadow.dy) - np.hypot(7, 6)) <= 3
    assert abs(p.strokes[0].width - 3) <= 1.5                 # measured off the lit side


def test_a_gradient_fill_at_any_angle_is_read_with_its_colours(core):
    img = _draw(core, fill=(255, 240, 60), fill2=(230, 40, 20), fill_angle=90, strokes=[((20, 20, 20), 4)])
    p = sp.read(img, core)
    assert p.fill.kind == "linear" and abs(p.fill.angle - 90) <= 15
    assert _close(p.fill.colour, (255, 240, 60), 60) and _close(p.fill.colour2, (230, 40, 20), 60)


def test_a_white_outline_on_white_paper_does_not_end_the_reading(core):
    # Invisible on the page, but the black line past it is real.
    img = _draw(core, page=(250, 250, 250), fill=(30, 60, 200), strokes=[((255, 255, 255), 5), ((10, 10, 10), 3)])
    p = sp.read(img, core)
    assert any(_close(s.colour, (10, 10, 10)) for s in p.strokes)


def test_a_redraw_that_does_not_match_lowers_the_confidence(core):
    img = _draw(core, fill=(30, 60, 200), strokes=[((255, 255, 255), 6), ((10, 10, 10), 3)])
    p = sp.read(img, core)
    p.strokes = p.strokes[:1]                                  # forget the black line
    sp._check(p, sp.to_lab(img), core, sp._distance(core)[0], np.ones_like(core),
              sp.to_lab(np.array([[p.page]], np.float32))[0, 0], reach=sp._reach(core))
    assert p.confidence < 0.9


def test_solid_letters_with_a_few_stray_specks_stay_flat_not_texture():
    # The SFX bench (2026-11-19): black letters whose fill caught a few grey
    # specks from their edge read as texture and were set plain with a note.
    core = _core()
    img = _draw(core, page=(240, 240, 240), fill=(10, 10, 10), strokes=[((250, 250, 250), 6)])
    ys, xs = np.nonzero(cv2.erode(core.astype(np.uint8), np.ones((5, 5), np.uint8)))
    pick = np.random.default_rng(0).choice(len(ys), len(ys) // 20, replace=False)   # 5 % specks
    img[ys[pick], xs[pick]] = (150, 150, 150)
    p = sp.read(img, core)
    assert p.fill.kind == "flat" and _close(p.fill.colour, (10, 10, 10))


def test_a_white_outline_on_a_white_page_is_kept_when_the_letter_finder_saw_it():
    # It draws nothing on the page, so the rings cannot see it; the letter
    # finder's outline colour says it is there (black + white, the commonest SFX).
    core = _core()
    img = _draw(core, page=(255, 255, 255), fill=(5, 5, 5), strokes=[((255, 255, 255), 8)])
    assert not sp.read(img, core).strokes
    p = sp.read(img, core, outline=(255, 255, 255))
    assert len(p.strokes) == 1 and _close(p.strokes[0].colour, (255, 255, 255))
    assert 2 <= p.strokes[0].width
    # A visible outline is read from the pixels, never invented.
    dark = _draw(core, page=(255, 255, 255), fill=(250, 250, 250), strokes=[((5, 5, 5), 5)])
    assert _close(sp.read(dark, core, outline=(255, 255, 255)).strokes[0].colour, (5, 5, 5))
