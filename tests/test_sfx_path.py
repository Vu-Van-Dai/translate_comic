"""Letters along a curve (comic/photoshop/sfx_path.py)."""

from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from comic.photoshop import sfx_path as P

FONT = Path(__file__).resolve().parents[1] / "assets" / "fonts" / "Anton-Regular.ttf"
pytestmark = pytest.mark.skipif(not FONT.exists(), reason="needs the Anton font")
W, H = 760, 360


def _letters(text, xs, ys, sizes, angles=None):
    core = np.zeros((H, W), bool)
    angles = angles if angles is not None else [0.0] * len(text)
    for ch, x, y, s, a in zip(text, xs, ys, sizes, angles):
        f = ImageFont.truetype(str(FONT), int(s))
        im = Image.new("L", (int(s * 2), int(s * 2)), 0)
        ImageDraw.Draw(im).text((s, s), ch, font=f, fill=255, anchor="mm")
        arr = np.array(im.rotate(-a, resample=Image.BICUBIC)) > 127
        y0, x0 = int(y - s), int(x - s)
        sub = core[y0:y0 + arr.shape[0], x0:x0 + arr.shape[1]]
        sub |= arr[:sub.shape[0], :sub.shape[1]]
    return core


def test_a_word_on_a_wave_gets_a_curve_through_its_letters_with_their_sizes():
    n = 9
    xs = np.linspace(80, 680, n)
    ys = 180 + 90 * np.sin((xs - 80) / 600 * 2 * np.pi)
    sizes = np.linspace(40, 90, n)
    path = P.path_of(_letters("AAAAAAAAH", xs, ys, sizes))
    assert path is not None and path["letters"] == n
    pts = np.array(path["points"])
    # The curve passes near every letter's centre, and runs past the end letters.
    for x, y in zip(xs, ys):
        assert np.hypot(pts[:, 0] - x, pts[:, 1] - y).min() < 25
    assert pts[0, 0] < xs[0] and pts[-1, 0] > xs[-1]
    # Small letters at the start, big ones at the end.
    assert path["heights"][1] < 0.7 * path["heights"][-2]


def test_a_straight_word_at_one_size_keeps_its_single_text_layer():
    xs = np.linspace(150, 600, 5)
    assert P.path_of(_letters("BOOOM", xs, [180] * 5, [70] * 5)) is None


def test_a_small_mark_is_not_a_swell():
    # "TAP!" with a small "!" -- not a word that grows.
    core = _letters("TAPP", [200, 280, 360, 440], [180] * 4, [80, 80, 80, 80])
    core |= _letters(".", [520], [205], [40])
    assert P.path_of(core) is None


def test_reading_order_follows_a_word_that_bends_back():
    # An arc: sorting by x alone would still work, but the chain must start at an end.
    t = np.linspace(np.pi * 0.9, np.pi * 0.1, 7)
    xs, ys = 380 + 250 * np.cos(t), 300 - 200 * np.sin(t)
    cs = P.order(P.cells(_letters("ABCDEFG", xs, ys, [60] * 7)))
    got = np.array([[c.x, c.y] for c in cs])
    assert got[0, 0] < got[-1, 0]
    assert all(np.hypot(*(got[i + 1] - got[i])) < 160 for i in range(len(got) - 1))
