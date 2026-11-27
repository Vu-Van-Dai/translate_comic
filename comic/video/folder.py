"""Videos from any folder of images -- the operator's channel folders.

    comic video folder "D:/Kênh/Kênh tiktok/bl/manhwa/omega complex" [--recipe split] [--track tt_...]

The operator keeps finished images per series in channel folders
(``D:/Kênh/Kênh tiktok/bl/<manga|manhua|manhwa|lụm nhặt>/<series>/``) and
wants one video per folder, saved beside the images (2026-10-14). Those
images are the operator's own material, outside the pipeline, so the
source rule of ``video/source.py`` (never *our* translation) does not apply.

Variety is the point -- "I want to avoid repetitive formats": each folder
gets a *recipe* (an editing style, below) and a track, and ``batch`` spreads
both so neighbouring videos never share either. Recipes reuse the renderer's
closed vocabulary (motions, transitions, effects, split screen); the length
follows the number of images (15-35 s), since a 3-image folder held for
40 s drags.
"""

from __future__ import annotations

import json
import random
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from comic.video import music as music_lib
from comic.video.schemas import HEIGHT, WIDTH, Crop, Effect, Fit, Motion, Shot, Transition

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".jfif", ".bmp", ".gif"}
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv"}


@dataclass
class Recipe:
    name: str
    about: str
    beats: int                       # beats per shot
    fit: Fit
    motions: list[Motion]
    transitions: list[Transition]
    tsec: float                      # transition length
    effects: list[Effect] = field(default_factory=list)
    background: str = "white"
    strength: float = 0.15
    split: bool = False              # two images stacked per shot
    moods: list[str] = field(default_factory=list)
    reuse: bool = False              # re-cut images (other crops) to fill the length
    captioned: bool = False          # needs a caption per image (written by the agent)
    #: The video's mood, which picks the music (``video/mood.py``, 2026-11-23).
    mood: str = "happy"


M, T, E, F = Motion, Transition, Effect, Fit
RECIPES: dict[str, Recipe] = {r.name: r for r in [
    Recipe("recap", "whole images on white, a hard cut every 4 beats, barely moving", 4, F.CONTAIN,
           [M.ZOOM_IN, M.STATIC], [T.CUT], 0.2, moods=["pop", "vpop", "upbeat", "emotional", "romantic"], mood="romantic"),
    Recipe("beat", "full-frame re-cuts every 2 beats, punch and shake, glitch switches", 2, F.COVER,
           [M.PUNCH, M.SHAKE, M.ZOOM_IN, M.DRIFT], [T.GLITCH, T.CUT, T.FLASH], 0.15, strength=0.6,
           moods=["kpop", "energetic", "phonk", "jpop"], reuse=True, mood="energetic"),
    Recipe("split", "two images stacked, long holds, soft dips to white", 8, F.COVER,
           [M.ZOOM_IN, M.DRIFT], [T.DIP_WHITE, T.FADE], 0.5, effects=[E.GLOW], split=True,
           moods=["vietnamese", "vpop", "romantic", "chill", "trending"], mood="romantic"),
    Recipe("pan", "each image travels top to bottom, crossfades", 6, F.COVER,
           [M.PAN_DOWN], [T.FADE], 0.6, strength=0.9, moods=["chill", "soft", "emotional", "jpop"], mood="chill"),
    Recipe("dreamy", "floating over a blurred copy, glow and slow fades", 5, F.CONTAIN,
           [M.ZOOM_IN, M.DRIFT, M.ZOOM_OUT], [T.FADE], 0.8, effects=[E.GLOW], background="blur",
           strength=0.3, moods=["romantic", "soft", "pop", "chill"], mood="romantic"),
    Recipe("night", "on black, vignette, dips through black", 5, F.CONTAIN,
           [M.ZOOM_OUT, M.DRIFT, M.ZOOM_IN], [T.DIP_BLACK], 0.7, effects=[E.VIGNETTE], background="black",
           strength=0.3, moods=["melancholic", "emotional", "sad", "chill"], mood="sad"),
    Recipe("flash", "full frame, white flash on every cut and a light glow", 4, F.COVER,
           [M.ZOOM_IN, M.PUNCH], [T.FLASH], 0.3, effects=[E.GLOW], strength=0.25,
           moods=["kpop", "pop", "upbeat", "cpop"], mood="happy"),
    Recipe("zoomblur", "push in and pull out, zoom-blur switches", 4, F.COVER,
           [M.ZOOM_IN, M.ZOOM_OUT], [T.ZOOM_BLUR], 0.35, strength=0.4,
           moods=["energetic", "jpop", "anime", "kpop", "phonk"], mood="energetic"),
    Recipe("whip", "quick whips and shakes, comedy timing", 3, F.CONTAIN,
           [M.PUNCH, M.SHAKE, M.STATIC], [T.WHIP], 0.25, strength=0.5,
           moods=["upbeat", "comedy", "trending", "vietnamese", "kpop"], reuse=True, mood="funny"),
    Recipe("slide", "images slide in over white, gentle drift", 4, F.CONTAIN,
           [M.DRIFT, M.ZOOM_IN], [T.SLIDE_UP, T.SLIDE_LEFT], 0.4, strength=0.25,
           moods=["pop", "cpop", "us", "vpop", "chill"], mood="happy"),
    # Measured on the operator's reference page (Lazy Kids Team reels, 2026-10-15,
    # 8-62K views): full-frame crops, one joking narration line per shot in white
    # bold with a dark outline, 2-4 s holds, zoom-blur / glitch / black-dip
    # switches over a trending remix. The captions are the agent's, per image.
    Recipe("caption", "full frame, a joking narration line on every shot, blur and glitch switches", 4, F.COVER,
           [M.ZOOM_IN, M.DRIFT, M.ZOOM_OUT, M.PUNCH], [T.ZOOM_BLUR, T.GLITCH, T.DIP_BLACK, T.FLASH], 0.3,
           strength=0.3, moods=["trending", "remix", "vpop", "cpop", "chinese", "halloween"], captioned=True, mood="funny"),
    # The same narration-per-shot format in two fixed moods (the operator, 2026-10-23:
    # each video should carry one clear vibe -- sad, cute, ... -- and the music is
    # chosen to match it). Sad: slow push-ins, dips through black, a vignette.
    # Cute: punchy zooms with flash and slide switches.
    Recipe("caption_sad", "narration per shot, slow drift, dips through black", 4, F.COVER,
           [M.ZOOM_IN, M.DRIFT, M.ZOOM_OUT], [T.DIP_BLACK, T.FADE], 0.6, effects=[E.VIGNETTE],
           background="black", strength=0.2, moods=["melancholic", "emotional", "sad"], captioned=True, mood="sad"),
    Recipe("caption_cute", "narration per shot, punchy zooms, flash and slide switches", 4, F.COVER,
           [M.PUNCH, M.ZOOM_IN, M.SHAKE, M.DRIFT], [T.FLASH, T.SLIDE_LEFT, T.WHIP], 0.3,
           strength=0.35, moods=["cute", "comedy", "upbeat"], captioned=True, mood="cute"),
]}

#: Reading time for a caption: seconds = clamp(base + chars / rate).
CAPTION_BASE, CAPTION_RATE, CAPTION_MIN, CAPTION_MAX = 1.3, 15.0, 2.4, 5.0
#: No shot holds longer than this (Shot.seconds caps at 8).
MAX_HOLD = 6.0


#: Whole-desktop captures (a browser, the taskbar) kept as notes -- not art.
#: Cropped "Screenshot_N.png" files *are* the art in many folders, so the
#: test is the size of a whole screen, not the name.
DESKTOP_SIZES = {(1920, 1080), (1366, 768), (1536, 864), (1600, 900), (2560, 1440), (1440, 900), (1280, 800)}


def images(folder: Path) -> list[Path]:
    out = []
    for f in sorted(folder.iterdir()):
        if not f.is_file() or f.suffix.lower() not in IMAGE_EXT:
            continue
        try:
            with Image.open(f) as im:
                if im.size in DESKTOP_SIZES:
                    continue
        except OSError:
            continue
        out.append(f)
    return out


def eligible(folder: Path) -> bool:
    """A leaf folder with images and no video yet (the operator's rule)."""
    if not folder.is_dir():
        return False
    entries = list(folder.iterdir())
    if any(e.is_dir() for e in entries):
        return False
    if any(e.suffix.lower() in VIDEO_EXT for e in entries):
        return False
    return bool(images(folder))


def target_seconds(n_images: int) -> float:
    return max(15.0, min(35.0, 3.2 * n_images))


def _crops(path: Path, recipe: Recipe) -> list[Crop | None]:
    """Framings of one image: the whole, then (for re-cut recipes) its halves."""
    with Image.open(path) as im:
        w, h = im.size
    out: list[Crop | None] = [None]
    if recipe.reuse or recipe.split:
        found = _detail_crops(path, w, h)
        if found:
            return out + found
        if h > w * 1.25:                       # tall: top and bottom halves
            out += [Crop(x1=0, y1=0, x2=w, y2=int(h * 0.55)), Crop(x1=0, y1=int(h * 0.45), x2=w, y2=h)]
        elif w > h * 1.25:                     # wide: left and right
            out += [Crop(x1=0, y1=0, x2=int(w * 0.55), y2=h), Crop(x1=int(w * 0.45), y1=0, x2=w, y2=h)]
        else:
            out += [Crop(x1=int(w * 0.15), y1=int(h * 0.1), x2=int(w * 0.85), y2=int(h * 0.8))]
    return out


#: A detail crop narrower than this (px) would be upscaled past ~4x on a 1080 frame.
DETAIL_MIN_WIDTH = 270
#: At most this many detail crops per image.
DETAILS_PER_IMAGE = 3


def _detail_crops(path: Path, w: int, h: int) -> list[Crop]:
    """Re-cut framings of one image that respect what is drawn (2026-11-23).

    The fixed halves cut across panel gutters and through faces (two empty
    half-balloons and a head sliced at the gutter, measured on Fancy Mate).
    Instead: each panel of a multi-panel image on its own, and a close
    framing around each large face, kept inside that face's panel. [] when
    nothing is found -- the caller falls back to the halves.
    """
    try:
        import numpy as np

        from comic.video.framing import subjects
        from comic.video.panels import detect_boxes

        with Image.open(path) as im:
            rgb = np.asarray(im.convert("RGB"))
        panels = [b for b in detect_boxes(rgb) if (b[2] - b[0]) * (b[3] - b[1]) <= 0.8 * w * h]
        faces = sorted(subjects(path).faces, key=lambda f: -f.area)
    except Exception:  # noqa: BLE001 - no detector: the caller's halves
        return []
    out: list[Crop] = []
    for x1, y1, x2, y2 in sorted(panels, key=lambda b: -(b[2] - b[0]) * (b[3] - b[1])):
        if x2 - x1 >= DETAIL_MIN_WIDTH and y2 - y1 >= 200:
            out.append(Crop(x1=int(x1), y1=int(y1), x2=int(x2), y2=int(y2)))
    for f in faces[:2]:
        # The face's panel bounds the framing (never across a gutter).
        home = next(((a, b, c, d) for a, b, c, d in panels if a <= f.centre[0] <= c and b <= f.centre[1] <= d),
                    (0, 0, w, h))
        fh = max(f.h, f.w)
        cw = max(DETAIL_MIN_WIDTH, min(home[2] - home[0], int(2.6 * fh)))
        ch = min(home[3] - home[1], int(cw * 16 / 9))
        cx, cy = f.centre[0], f.y1 + 0.9 * fh            # the face in the upper part of the frame
        x1 = int(min(max(cx - cw / 2, home[0]), home[2] - cw))
        y1 = int(min(max(cy - ch / 2, home[1]), home[3] - ch))
        if cw >= DETAIL_MIN_WIDTH and ch >= 200 and x1 >= 0 and y1 >= 0:
            out.append(Crop(x1=x1, y1=y1, x2=x1 + cw, y2=y1 + ch))
    # Distinct framings only.
    seen, keep = [], []
    for c in out:
        if all(abs(c.x1 - s.x1) + abs(c.y1 - s.y1) + abs(c.x2 - s.x2) + abs(c.y2 - s.y2) > 0.15 * (w + h) for s in seen):
            seen.append(c)
            keep.append(c)
    return keep[:DETAILS_PER_IMAGE]


def frame_crop(path: Path, crop: Crop | None, aspect: float) -> Crop | None:
    """For a full-frame (cover) shot: the ``aspect`` (w/h) window of ``crop``
    (or the whole image), centred across but anchored near the top -- faces
    sit in the upper part of a figure, and a centred window on a tall image
    lands on legs (measured on the first beat test)."""
    with Image.open(path) as im:
        W, H = im.size
    x1, y1, x2, y2 = (crop.x1, crop.y1, crop.x2, crop.y2) if crop else (0, 0, W, H)
    w, h = x2 - x1, y2 - y1
    # Since 2026-11-23: the window that keeps faces whole and does not cut a
    # balloon (``framing.window``); the fixed placement below only without faces.
    try:
        from comic.video.framing import subjects, window

        found = subjects(path).within(x1, y1, x2, y2)
    except Exception:  # noqa: BLE001 - no detector
        found = None
    if found is not None and found.faces:
        nw, nh = (int(h * aspect), h) if w / h >= aspect else (w, int(w / aspect))
        fx, fy = window(found, nw, nh)
        return Crop(x1=x1 + int(fx), y1=y1 + int(fy), x2=x1 + int(fx) + nw, y2=y1 + int(fy) + nh)
    if w / h >= aspect:                        # wide enough: centre across
        nw = int(h * aspect)
        x1 += (w - nw) // 2
        return Crop(x1=x1, y1=y1, x2=x1 + nw, y2=y2)
    nh = int(w / aspect)
    top = y1 + int((h - nh) * 0.18)
    return Crop(x1=x1, y1=top, x2=x2, y2=top + nh)


def best_start(track, seconds: float) -> float:
    """Start on a bar inside the loudest stretch of ``seconds`` (``edit.best_start``)."""
    from comic.video.edit import best_start as start_on_bar

    return start_on_bar(music_lib.analyse(track), music_lib.structure(track), seconds)


def _strength(recipe: Recipe, energy: float) -> float:
    """The recipe's strength, a little more in a loud section, a little less in a quiet one."""
    return round(min(1.0, max(0.0, recipe.strength * (0.75 + 0.5 * energy))), 3)


def plan(folder: Path, recipe: Recipe, track, seed: int, only: list[Path] | None = None,
         captions: dict[str, tuple[str, str]] | None = None,
         ) -> tuple[list[tuple[Shot, Path, Path | None]], float, float]:
    """Shots for ``folder``: (shot, image, partner image), the music start and length.

    ``only`` picks and orders the images (two videos from one folder);
    ``captions`` maps an image's file name to (text, position) for the
    ``caption`` recipe -- every captioned image is shown once, held for as
    long as its line takes to read.

    Since 2026-11-23 (``comic/video/edit.py``) the cuts follow the track --
    beats, bar starts, a cut at every section change, faster in loud sections
    of a fast recipe -- and each shot's motion and transition are chosen from
    what it shows and what the music does at that moment, within the recipe's
    own motions and transitions, instead of rotating by image order.
    """
    from comic.video import edit
    from comic.video.music import section_at

    rng = random.Random(seed)
    imgs = list(only) if only else images(folder)
    info, struct = music_lib.analyse(track), music_lib.structure(track)
    strength = struct.get("beat_strength") or []
    beats_all = info.get("beats") or []
    recent: list[Motion] = []

    def hit_at(t: float) -> float:
        if not beats_all or not strength:
            return 0.5
        k = min(range(len(beats_all)), key=lambda q: abs(beats_all[q] - t))
        return strength[k] if abs(beats_all[k] - t) < 0.15 else 0.3

    if recipe.captioned:
        from comic.video.schemas import TextOverlay, TextPos
        lengths = []
        for p in imgs:
            text, _pos = (captions or {}).get(p.name, ("", "center"))
            lengths.append(min(CAPTION_MAX, max(CAPTION_MIN, CAPTION_BASE + len(text) / CAPTION_RATE)) if text else 2.6)
        start = best_start(track, sum(lengths) + 1.0)
        shots, t = [], start
        for i, (p, secs) in enumerate(zip(imgs, lengths)):
            text, pos = (captions or {}).get(p.name, ("", "center"))
            sec_i, energy = section_at(struct.get("sections") or [], t)
            change = i > 0 and section_at(struct.get("sections") or [], t - 0.2)[0] != sec_i
            crop = frame_crop(p, None, WIDTH / HEIGHT)
            content = edit.content_of(p, (crop.x1, crop.y1, crop.x2, crop.y2) if crop else None)
            motion = edit.choose_motion(content, recipe.motions, energy, hit_at(t), recent)
            recent.append(motion)
            kw = dict(panel="p000_k0", seconds=round(secs, 3), motion=motion, strength=_strength(recipe, energy),
                      transition=edit.choose_transition(recipe.transitions, change, hit_at(t), i),
                      transition_seconds=recipe.tsec, fit=recipe.fit, effects=list(recipe.effects), crop=crop)
            if text:
                kw["text"] = TextOverlay(text=text, position=TextPos(pos), start=0.15)
            shots.append((Shot(**kw), p, None))
            t += secs
        seconds = sum(s.seconds for s, _, _ in shots)
        return shots, start, seconds

    bpm = info["bpm"] or 100.0                 # ambient tracks have no detectable beat
    beat = 60.0 / bpm
    total = target_seconds(len(imgs))
    if recipe.split:
        units = [(imgs[i], imgs[(i + 1) % len(imgs)]) for i in range(0, len(imgs), 2)]
        cycle = False
    elif recipe.reuse:
        whole = [(p, None) for p in imgs]
        parts = [(p, c) for p in imgs for c in _crops(p, recipe) if c is not None]
        rng.shuffle(parts)
        units = whole + parts                  # every image once, then details
        cycle = True
    else:
        units = [(p, None) for p in imgs]
        cycle = False
    # Each image at most once unless the recipe re-cuts; few images hold longer
    # (a 3-image folder looped to 15 s showed every image three times).
    per_beats = recipe.beats
    if not cycle:
        per_beats = max(recipe.beats, int(round(total / max(1, len(units)) / beat / 2)) * 2)
        while per_beats * beat > MAX_HOLD and per_beats > 2:
            per_beats -= 2
    start = best_start(track, total + 1.0)
    fast = recipe.reuse or recipe.beats <= 3
    grid = edit.cut_grid(info, struct, start, 200 if cycle else len(units), per_beats, total, fast)
    if not grid:                               # no beats: even lengths, as before
        n = max(4, round(total / (recipe.beats * beat))) if cycle else len(units)
        per = min(MAX_HOLD, max(2.0, total / n))
        grid = [(round(per, 3), 0.5, 0.5, False)] * n
    shots = []
    for i, (secs, energy, hit, change) in enumerate(grid):
        u = units[i % len(units)]
        kw = dict(panel="p000_k0", seconds=secs, strength=_strength(recipe, energy),
                  transition=edit.choose_transition(recipe.transitions, change, hit, i),
                  transition_seconds=recipe.tsec, fit=recipe.fit, effects=list(recipe.effects))
        if recipe.split:
            a, b = u
            ca, cb = frame_crop(a, None, WIDTH / (HEIGHT / 2)), frame_crop(b, None, WIDTH / (HEIGHT / 2))
            ma = edit.choose_motion(edit.content_of(a, (ca.x1, ca.y1, ca.x2, ca.y2) if ca else None),
                                    recipe.motions, energy, hit, recent)
            recent.append(ma)
            mb = edit.choose_motion(edit.content_of(b, (cb.x1, cb.y1, cb.x2, cb.y2) if cb else None),
                                    recipe.motions, energy, 0.0, [ma, ma])
            shots.append((Shot(**kw, motion=ma, crop=ca, crop2=cb, panel2="p000_k0", motion2=mb), a, b))
            continue
        p, crop = u
        if recipe.fit is F.COVER and recipe.motions != [M.PAN_DOWN]:
            crop = frame_crop(p, crop, WIDTH / HEIGHT)
        content = edit.content_of(p, (crop.x1, crop.y1, crop.x2, crop.y2) if crop else None)
        kw["motion"] = edit.choose_motion(content, recipe.motions, energy, hit, recent)
        recent.append(kw["motion"])
        if crop is not None:
            kw["crop"] = crop
        shots.append((Shot(**kw), p, None))
    seconds = sum(s.seconds for s, _, _ in shots)
    return shots, start, seconds


def safe_name(text: str) -> str:
    return re.sub(r'[\\/:*?"<>|\t\r\n]+', " ", text).strip()[:80] or "track"


def render_folder(folder: Path, recipe_name: str, track_id: str, seed: int = 0, log=print,
                  only: list[Path] | None = None, captions: dict[str, tuple[str, str]] | None = None,
                  out_name: str | None = None) -> Path:
    from comic.video.render import Timeline, encode, mux, prepare

    recipe = RECIPES[recipe_name]
    track = music_lib.library()[track_id]
    shots, start, _ = plan(folder, recipe, track, seed, only, captions)
    info = music_lib.analyse(track)
    durations = music_lib.snap_cuts([s.seconds for s, _, _ in shots], info["beats"], start)
    beats_video = [round(b - start, 3) for b in info["beats"] if start <= b <= start + sum(durations) + 1]
    face = "Anton-Regular.ttf" if recipe.captioned else "BeVietnamPro-Bold.ttf"
    prepared, t = [], 0.0
    for i, ((shot, img, img2), secs) in enumerate(zip(shots, durations)):
        shot = shot.model_copy(update={"seconds": secs})
        with Image.open(img) as im:
            box = (0, 0, *im.size)
        if img2 is not None:
            half = (WIDTH, HEIGHT // 2)
            top = prepare(shot, img, box, t, secs, [], "BeVietnamPro-Bold.ttf", i + seed, recipe.background, half)
            with Image.open(img2) as im2:
                box2 = (0, 0, *im2.size)
            lower = shot.model_copy(update={"motion": shot.motion2 or shot.motion, "crop": shot.crop2})
            top.partner = prepare(lower, img2, box2, t, secs, [], "BeVietnamPro-Bold.ttf", i + 500 + seed,
                                  recipe.background, half)
            prepared.append(top)
        else:
            prepared.append(prepare(shot, img, box, t, secs, [], face, i + seed, recipe.background))
        t += secs
    timeline = Timeline(prepared, beats_video)
    total = timeline.seconds
    name = out_name or f"edit - {safe_name(track.title)} - {safe_name(track.artist)}.mp4"
    with tempfile.TemporaryDirectory(prefix="comic_folder_") as tmp:
        tmp = Path(tmp)
        picture = encode(timeline, tmp / "picture.mp4",
                         lambda n, tt, im: log(f"  {tt:5.1f}s / {total:.1f}s") if n % 300 == 0 else None)
        audio = music_lib.prepare_audio(track, start, total, tmp / "music.wav")
        final = mux(picture, audio, tmp / "video.mp4", total)
        out = folder / name
        shutil.copy2(final, out)
    return out


def sample_sheet(video: Path, out: Path, every: float = 1.5) -> Path:
    """A contact sheet of frames, for checking a rendered folder video."""
    import subprocess

    ff = music_lib.ffmpeg()
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([ff, "-v", "error", "-i", str(video), "-vf", f"fps=1/{every},scale=216:384",
                        str(Path(tmp) / "f%03d.png")], check=True)
        frames = sorted(Path(tmp).glob("f*.png"))
        cols = 10
        rows = (len(frames) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * 220, rows * 388), (40, 40, 40))
        for i, f in enumerate(frames):
            sheet.paste(Image.open(f), ((i % cols) * 220 + 2, (i // cols) * 388 + 2))
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    return out


def assign(folders: list[Path], tracks: list, seed: int = 7) -> list[tuple[Path, str, str]]:
    """Spread recipes: no recipe twice in a row. Each video's track fits its
    mood (``mood.pick``); among the tracks that fit, the least used wins."""
    rng = random.Random(seed)
    names = list(RECIPES)
    uses = {t.id: 0 for t in tracks}
    out, last = [], None
    for i, folder in enumerate(folders):
        imgs = images(folder)
        tall = sum(1 for p in imgs if (lambda s: s[1] > s[0] * 1.5)(Image.open(p).size)) >= max(1, len(imgs) // 2)
        choices = [n for n in names if n != last and not RECIPES[n].captioned
                   and (n != "pan" or tall) and (n != "split" or len(imgs) >= 4)
                   and (not RECIPES[n].reuse or len(imgs) >= 4)]
        if folder.parent.name.lower() == "manga":
            # Black-and-white full pages: a full-frame crop throws half the page away.
            choices = [n for n in choices if RECIPES[n].fit is F.CONTAIN or n == "pan"] or choices
        if "meme" in folder.name.lower():
            choices = [n for n in choices if n in ("whip", "beat")] or choices
        r = choices[rng.randrange(len(choices))]
        last = r
        # The music follows the video's mood first; variety only among the
        # tracks that fit it (the operator, 2026-11-23: a sad edit must not
        # get a cheerful song just because that song was least used).
        from comic.video import mood as mood_lib

        mood = mood_lib.video_mood([RECIPES[r].mood], folder)
        pick = mood_lib.pick(tracks, mood, uses, rng)
        if pick is None:                       # nothing fits: the old spread
            low = min(uses.values())
            pool = [t for t in tracks if uses[t.id] == low]
            matching = [t for t in pool if set(t.moods) & set(RECIPES[r].moods)]
            pick = rng.choice(matching or pool)
        uses[pick.id] += 1
        out.append((folder, r, pick.id))
    return out


def batch_state(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
