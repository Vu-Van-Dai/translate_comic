"""SFX benchmark: a fixed set of hard SFX, scored before a change to the SFX reading ships.

usage:
  python scripts/sfx_bench.py run [--sheet PATH] [--accept]   score every case, compare with the baseline
  python scripts/sfx_bench.py capture SERIES CHAPTER REGION NAME   add a case from a chapter's SFX answer

Each case is ``tests/fixtures/sfx_bench/<name>/`` with ``source.png`` (a crop
of the original page) and ``core.png`` (the letters' fill, as the pipeline
found it when the case was captured), plus an entry in ``cases.yaml`` naming
the look a letterer would recreate -- fill, outlines inner to outer, glow,
shadow, whether the letters run along a curve. The crops live in the
fixtures, not the workspace, because a finished chapter's workspace images
are deleted.

A case is scored on what the reading (``sfx_profile.read``, ``sfx_path.path_of``)
makes of the frozen core:

- ``structure``: share of the labelled facts it gets right (fill kind, the
  letters' colour within ``COLOUR_OK``, number of outlines, glow, shadow,
  curve);
- ``colour``: mean Lab distance between the labelled and the read colours
  (fill and each outline, when the count matches);
- ``error`` / ``confidence``: the reading's own redraw check (mean Lab
  distance in the effect zone, share explained);
- ``placement``: for a curve, how far the letters sit from the fitted path,
  in letter heights.

``run`` compares with ``baseline.json`` and exits 1 when any case got worse
(a fact lost, colour or redraw error up by more than ``TOL_*``); ``--accept``
writes the current scores as the new baseline. ``--sheet`` writes a
side-by-side sheet (source | core | redraw) with the labelled and read looks
for the operator to rate.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

BENCH = ROOT / "tests" / "fixtures" / "sfx_bench"
CASES = BENCH / "cases.yaml"
BASELINE = BENCH / "baseline.json"
#: Crop margin around the SFX box: the effect reach (<= 48 px) plus a glow.
PAD = 72
#: How much worse a case may score before ``run`` calls it a regression.
TOL_STRUCTURE = 1e-6
TOL_COLOUR = 4.0
TOL_ERROR = 2.0
TOL_CONFIDENCE = 0.1
#: A read colour within this Lab distance of the labelled one counts as right.
COLOUR_OK = 20.0


def _load_cases() -> list[dict]:
    import yaml

    if not CASES.exists():
        return []
    return yaml.safe_load(CASES.read_text(encoding="utf-8")) or []


def _images(name: str) -> tuple[np.ndarray, np.ndarray, dict | None]:
    """A case's crop and its letters' fill core.

    A case captured from a chapter keeps the detector's mask and the SFX
    answer's measuring options (``measure.json``), and its core is found
    again by today's code (``measure`` + ``profile_core``) -- so a change to
    how letters are found is scored too. A case with only ``core.png`` (an
    operator's screenshot, no detector run) uses that core as drawn.
    """
    import cv2
    from PIL import Image

    # k-means seeds from OpenCV's global generator: reset it, so a case's
    # result does not depend on which cases ran before it.
    cv2.setRNGSeed(0)
    d = BENCH / name
    src = np.array(Image.open(d / "source.png").convert("RGB"))
    if (d / "measure.json").exists():
        from comic.photoshop.sfx import measure, profile_core
        from comic.schemas import BBox

        spec = json.loads((d / "measure.json").read_text(encoding="utf-8"))
        mask = np.array(Image.open(d / "mask.png").convert("L"))
        m = measure(src, mask, BBox(**spec["box"]), **spec["options"])
        if spec.get("outline") is not None:
            m["outlined"] = spec["outline"]
        return src, profile_core(src, m), m
    core = np.array(Image.open(d / "core.png").convert("L")) > 127
    return src, core, None


def _read(src: np.ndarray, core: np.ndarray, m: dict | None):
    """The reading the builder makes (``sfx.read_profile``) -- with the letter
    finder's outline when the case has one."""
    from comic.photoshop import sfx_profile as sp
    from comic.photoshop.sfx import read_profile

    prof = read_profile(src, m) if m is not None else None
    return prof if prof is not None else sp.read(src, core)


def _lab(rgb) -> np.ndarray:
    from comic.photoshop import sfx_profile as sp

    return sp.to_lab(np.array([[rgb]], np.float32).reshape(1, 1, 3))[0, 0]


def _de(a, b) -> float:
    return float(np.linalg.norm(_lab(a) - _lab(b)))


def _fill_kind(kind: str) -> str:
    return "gradient" if kind in ("linear", "radial") else kind


def score(case: dict) -> dict:
    """One case's reading and scores."""
    from comic.photoshop import sfx_profile as sp
    from comic.photoshop.sfx import PROFILE_MIN
    from comic.photoshop.sfx_path import cells, letters_of, order, path_of

    src, core, m = _images(case["name"])
    t0 = time.perf_counter()
    prof = _read(src, core, m)
    path = path_of(core)
    secs = time.perf_counter() - t0
    exp = case.get("expect", {})

    facts, right = [], 0
    colours = []
    if "fill" in exp:
        kind, colour = exp["fill"][0], exp["fill"][1] if len(exp["fill"]) > 1 else None
        facts.append(("fill", _fill_kind(prof.fill.kind) == kind))
        if colour is not None:
            # The letters' own colour: a fill read as its outline's colour
            # (black letters read as white ones) is the costliest mistake.
            de = _de(colour, prof.fill.colour)
            facts.append(("ink", de < COLOUR_OK))
            colours.append(de)
    if "strokes" in exp:
        want = exp["strokes"]
        strokes = prof.strokes
        if not want and len(strokes) == 1 and _de(strokes[0].colour, prof.page) < 2 * sp.PAGE:
            # An outline the page's colour draws nothing on the page: kept
            # deliberately (``sfx_profile._hidden_stroke``), it equals none.
            strokes = []
        ok = len(want) == len(strokes)
        facts.append(("strokes", ok))
        if ok:
            colours += [_de(w, s.colour) for w, s in zip(want, strokes)]
    if "glow" in exp:
        facts.append(("glow", bool(exp["glow"]) == (prof.glow is not None)))
        if exp["glow"] and prof.glow is not None and isinstance(exp["glow"], list):
            colours.append(_de(exp["glow"], prof.glow.colour))
    if "shadow" in exp:
        facts.append(("shadow", bool(exp["shadow"]) == (prof.shadow is not None)))
    if "curve" in exp:
        facts.append(("curve", bool(exp["curve"]) == (path is not None)))
    right = sum(1 for _f, ok in facts if ok)

    placement = None
    if path is not None:
        pts = np.array(path["points"], np.float64)
        cs = letters_of(order(cells(core)))
        if cs:
            d = [float(np.min(np.hypot(pts[:, 0] - c.x, pts[:, 1] - c.y))) / max(c.h, 1.0) for c in cs]
            placement = round(float(np.mean(d)), 3)

    return {
        "structure": round(right / len(facts), 3) if facts else None,
        "wrong": [f for f, ok in facts if not ok],
        "colour": round(float(np.mean(colours)), 1) if colours else None,
        "colour_ok": round(float(np.mean([c < COLOUR_OK for c in colours])), 3) if colours else None,
        "error": round(float(prof.error), 1),
        "confidence": round(float(prof.confidence), 3),
        "used": bool(prof.confidence >= PROFILE_MIN),
        "placement": placement,
        "secs": round(secs, 2),
        "read": _describe(prof, path),
    }


def _describe(prof, path) -> str:
    f = prof.fill
    s = f"fill {f.kind} {tuple(f.colour)}" + (f"->{tuple(f.colour2)}" if f.colour2 else "")
    s += " | strokes " + (" + ".join(f"{tuple(k.colour)}x{k.width:g}" for k in prof.strokes) or "none")
    if prof.glow:
        s += f" | glow {tuple(prof.glow.colour)}x{prof.glow.size:g}"
    if prof.shadow:
        s += f" | shadow ({prof.shadow.dx:.0f},{prof.shadow.dy:.0f})"
    if path:
        s += f" | curve {path['letters']} letters"
    return s


def _regressions(now: dict, base: dict) -> list[str]:
    out = []
    for name, b in base.items():
        n = now.get(name)
        if n is None:
            out.append(f"{name}: case missing")
            continue
        if b["structure"] is not None and (n["structure"] or 0) < b["structure"] - TOL_STRUCTURE:
            out.append(f"{name}: structure {b['structure']} -> {n['structure']} (wrong: {', '.join(n['wrong'])})")
        if b["colour"] is not None and n["colour"] is not None and n["colour"] > b["colour"] + TOL_COLOUR:
            out.append(f"{name}: colour dE {b['colour']} -> {n['colour']}")
        if n["error"] > b["error"] + TOL_ERROR and b["error"] < 99:
            out.append(f"{name}: redraw error {b['error']} -> {n['error']}")
        if n["confidence"] < b["confidence"] - TOL_CONFIDENCE:
            out.append(f"{name}: confidence {b['confidence']} -> {n['confidence']}")
    return out


def run(sheet: Path | None = None, accept: bool = False) -> int:
    cases = _load_cases()
    results = {c["name"]: score(c) for c in cases}
    for c in cases:
        r = results[c["name"]]
        mark = "ok " if r["structure"] == 1.0 else "-- "
        print(f"{mark}{c['name']:<22} struct={r['structure']} colour={r['colour']} err={r['error']} "
              f"conf={r['confidence']}{' place=' + str(r['placement']) if r['placement'] is not None else ''}"
              f"{'  wrong: ' + ', '.join(r['wrong']) if r['wrong'] else ''}")
    s = [r["structure"] for r in results.values() if r["structure"] is not None]
    col = [r["colour_ok"] for r in results.values() if r["colour_ok"] is not None]
    used = sum(r["used"] for r in results.values())
    print(f"\n{len(results)} cases: structure {np.mean(s):.3f} | all facts right {sum(x == 1.0 for x in s)}/{len(s)} "
          f"| colours right {np.mean(col):.3f} | profile used {used}/{len(results)} "
          f"| {sum(r['secs'] for r in results.values()):.1f}s")
    if sheet:
        _sheet(cases, results, sheet)
        print(f"sheet: {sheet}")
    if accept:
        BASELINE.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"baseline written: {BASELINE}")
        return 0
    if BASELINE.exists():
        bad = _regressions(results, json.loads(BASELINE.read_text(encoding="utf-8")))
        if bad:
            print("\nREGRESSIONS:\n  " + "\n  ".join(bad))
            return 1
        print("no regressions against the baseline")
    return 0


def _sheet(cases: list[dict], results: dict, out: Path) -> None:
    import cv2
    from PIL import Image, ImageDraw, ImageFont

    from comic.photoshop import sfx_profile as sp

    try:
        font = ImageFont.truetype(str(ROOT / "assets" / "fonts" / "Itim-Regular.ttf"), 15)
    except OSError:
        font = ImageFont.load_default()
    rows = []
    for i, c in enumerate(cases, 1):
        src, core, m = _images(c["name"])
        prof = _read(src, core, m)
        dist, _ = sp._distance(core)
        model, _a = sp.render(prof, core, dist, sp.to_lab(src))
        red = np.clip(cv2.cvtColor(model.astype(np.float32), cv2.COLOR_LAB2RGB) * 255, 0, 255).astype(np.uint8)
        tile = np.concatenate([src, np.stack([core.astype(np.uint8) * 255] * 3, -1), red], axis=1)
        scale = min(1.0, 900 / tile.shape[1], 220 / tile.shape[0])
        tile = cv2.resize(tile, (int(tile.shape[1] * scale), int(tile.shape[0] * scale)), interpolation=cv2.INTER_AREA)
        r = results[c["name"]]
        text = Image.new("RGB", (1500, max(tile.shape[0], 92)), "white")
        d = ImageDraw.Draw(text)
        d.text((8, 4), f"#{i} {c['name']}  {c.get('text', '')}", fill=(160, 0, 0), font=font)
        d.text((8, 24), "want: " + _want(c.get("expect", {})), fill=(0, 0, 0), font=font)
        d.text((8, 44), "read: " + r["read"], fill=(0, 0, 120), font=font)
        d.text((8, 64), f"struct {r['structure']}  colour dE {r['colour']}  redraw err {r['error']}  "
                        f"conf {r['confidence']}" + (f"  WRONG: {', '.join(r['wrong'])}" if r["wrong"] else ""),
               fill=(0, 110, 0) if not r["wrong"] else (200, 0, 0), font=font)
        row = np.full((max(tile.shape[0], text.height) + 6, 900 + 1500, 3), 255, np.uint8)
        row[:tile.shape[0], :tile.shape[1]] = tile
        row[:text.height, 900:] = np.array(text)
        row[-3:] = 160
        rows.append(row)
    Image.fromarray(np.concatenate(rows)).save(out)


def _want(e: dict) -> str:
    parts = []
    if "fill" in e:
        parts.append(f"fill {e['fill'][0]}" + (f" {tuple(e['fill'][1])}" if len(e["fill"]) > 1 else ""))
    if "strokes" in e:
        parts.append("strokes " + (" + ".join(str(tuple(s)) for s in e["strokes"]) or "none"))
    if e.get("glow"):
        parts.append("glow" + (f" {tuple(e['glow'])}" if isinstance(e["glow"], list) else ""))
    if e.get("shadow"):
        parts.append("shadow")
    if e.get("curve"):
        parts.append("curve")
    return " | ".join(parts)


def capture(series: str, chapter: str, region: str, name: str) -> None:
    """Freeze one SFX of a chapter (its SFX answer, as the builder measures it) as a case."""
    from PIL import Image

    from comic.image_processing.mask import refine_page_mask, with_erase_boxes
    from comic.paths import ChapterPaths
    from comic.paths import SeriesPaths
    from comic.photoshop.sfx import dropped_regions, load_response, measure, profile_core, series_ink_rule
    from comic.stages import analysis_for
    from comic.state.store import ChapterStore
    from comic.vision.analyze import load_mask
    from comic.vision.detector import load_page

    ch = float(chapter) if "." in chapter else int(chapter)
    paths = ChapterPaths(series, ch)
    page = int(region[1:4])
    rec = next(p for p in ChapterStore(paths).load().pages if p.page == page)
    analysis = analysis_for(paths, page)
    image = load_page(paths.source_pages / rec.filename)
    page_mask = with_erase_boxes(refine_page_mask(image, load_mask(paths.mask_file(page)), analysis.regions),
                                 analysis.regions)
    item = load_response(paths).get(region)
    byid = {r.id: r for r in analysis.regions}
    # The builder's own options (photoshop/sfx.py: sfx_layers), so the case
    # measures the letters exactly as a PSD build does.
    kw: dict = {"ink_rule": series_ink_rule(SeriesPaths(series).fonts_file)}
    outline = None
    if item is not None:
        if item.parts or item.poly:
            raise SystemExit(f"{region}: parts/poly SFX are not supported as bench cases")
        boxes = {c.region_id: c.bbox for c in dropped_regions(paths, page, rec.filename)}
        box = item.bbox or boxes.get(region) or byid[region].bbox
        kw.update(by_colour=item.bbox is not None and item.letters in ("colour", "ink", "area"),
                  ink_rule=item.ink or kw["ink_rule"], angle=item.angle, grow=item.grow,
                  whole=item.letters == "whole", halo=item.halo,
                  ink_only=item.letters == "ink", area=item.letters == "area")
        outline = item.outline
    else:
        box = byid[region].bbox
    m = measure(image, page_mask, box, **kw)
    if outline is not None:
        m["outlined"] = outline
    core = profile_core(image, m)
    h, w = image.shape[:2]
    y0, y1 = max(0, box.y1 - PAD), min(h, box.y2 + PAD)
    x0, x1 = max(0, box.x1 - PAD), min(w, box.x2 + PAD)
    d = BENCH / name
    d.mkdir(parents=True, exist_ok=True)
    Image.fromarray(image[y0:y1, x0:x1, :3]).save(d / "source.png")
    Image.fromarray((core[y0:y1, x0:x1] * 255).astype(np.uint8)).save(d / "core.png")
    Image.fromarray(page_mask[y0:y1, x0:x1].astype(np.uint8)).save(d / "mask.png")
    spec = {"origin": f"{series} ch.{chapter} {region}",
            "box": {"x1": box.x1 - x0, "y1": box.y1 - y0, "x2": box.x2 - x0, "y2": box.y2 - y0},
            "options": kw, "outline": outline}
    (d / "measure.json").write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
    text = byid[region].source_text if region in byid else ""
    print(f"captured {name}: {series} ch.{chapter} {region} {text!r} -> {d}")
    print("now add its entry (expect: fill / strokes / glow / shadow / curve) to", CASES)


def main() -> int:
    from comic.console import setup_console

    setup_console()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--sheet", type=Path)
    r.add_argument("--accept", action="store_true")
    c = sub.add_parser("capture")
    c.add_argument("series")
    c.add_argument("chapter")
    c.add_argument("region")
    c.add_argument("name")
    a = ap.parse_args()
    if a.cmd == "run":
        return run(a.sheet, a.accept)
    capture(a.series, a.chapter, a.region, a.name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
