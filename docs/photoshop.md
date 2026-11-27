# Photoshop route (`comic ps`)

Read this before running any `comic ps` command: building PSDs, the SFX pass, notes,
watermark erasing, and publishing as WebP.

Moved here from CLAUDE.md word for word (2026-10-20) so the everyday rules stay
short; CLAUDE.md links to this file. The rules below are as binding as CLAUDE.md's.

## Photoshop route (`comic ps`) -- separate from the pipeline

A second output for a chapter that has already been rendered: per page, a
layered PSD with **editable** Vietnamese text (group "Vietnamese text" over
"Cleaned", with the hidden "Original" at the bottom) plus a PNG preview, in
`workspace/<series>/<chapter>/photoshop/`. It reads the pipeline's artifacts
and never writes to them or to `library/`.

```
comic ps check                       # COM reachable? which fonts can Photoshop see?
comic ps fonts --series NAME         # per-user font install; restart Photoshop after
comic ps build --series NAME -c N [--clean pipeline|hybrid|content-aware]
```

- **It makes no typesetting decisions of its own.** `photoshop/plan.py` calls
  the same `fit_areas` / `layout_region` / `source_size_cap` as
  `render_page`, and a test pins the two together. Only the medium changes.
- **Typer Tools styles for the operator's own typing** (2026-10-27): one
  folder per series in the Typer Tools panel, holding that series' faces
  (dialogue, caption/narration, shout, whisper, aside, phone, SFX) at the
  pipeline's case, leading and a measured size, centred, no hyphenation.
  `python scripts/typer_styles.py [--install]` writes
  `typertools/TyperToolsExport.json` (panel: Settings > Import) and, with
  `--install`, the panel's own `storage` file (backup kept; close the panel
  first or it overwrites the file). Add a series to `SERIES` there. Styles
  carry no stroke -- add the white outline of an SFX as a layer style.
- **Fonts live in `C:\Program Files\Common Files\Adobe\Fonts`** (made
  2026-10-13, all 23 project faces copied in, admin rights needed once).
  Photoshop loads that folder at startup without a Windows install. A
  per-user Windows install added mid-session was *never* seen by Photoshop
  -- not after restarts, `AddFontResource` or clearing CT Font Cache. Copy
  any new or repaired face there (elevated), then restart Photoshop.
- **Photoshop sees installed fonts only, read at startup**, addressed by
  PostScript name. A missing face silently falls back, so `build` refuses to
  run until every face is visible.
- **One `DoJavaScript` per page.** The page is built by one JSX script with
  its plan inlined as a JS literal -- per-property COM calls are slow, and
  ExtendScript has no `JSON` object.
- **Opening a file twice returns the same document.** Closing a "second"
  copy closes the page being built; duplicate the layer in place instead.
- **Content-Aware Fill is a trade, not an upgrade** (measured on ch.54):
  `hybrid` removed the pipeline's smear across a bubble edge but redrew the
  outline through a word, and left a smudge elsewhere. `pipeline` is the
  default; the PSD exists so an operator can finish such spots by hand.
- PSD text matches the PIL render to within glyph anti-aliasing; leading is
  set from PIL's first and last baselines so multi-line blocks do not drift.

### Publishing the Photoshop route, as WebP

`comic ps publish --series NAME -c N` replaces **every** page of the chapter
in `library/` -- the Photoshop PNG where one exists, the original for a page
with nothing translated -- and removes each page's previous file, so a page
never exists in two formats. It refuses if any translated page has no
Photoshop build: half a chapter from each route would look finished.

Pages are renumbered 001, 002, ... over excluded inserts, which close up.
A page held back for its content (`comic exclude ... -p N --held`, the
operator 2026-10-27) keeps its number instead, and whatever file the
operator puts at that number in `library/` is never removed by a republish.

Default output is **WebP quality 95**. Measured over 24 pages of this
series:

| setting | size vs PNG | worst PSNR | worst SSIM |
|---|---|---|---|
| lossless | 42% | -- | 1.0000 |
| **q95** | **14.6%** | **47.5 dB** | **0.9953** |
| q90 | 10.3% | 44.7 dB | 0.9913 |

No difference is visible at q95 even in fine coloured hatching at 3x zoom,
which is where WebP's half-resolution chroma would show first. Ch.46 went
30.1 MB -> 4.5 MB.

**Caveat:** the pipeline's own `publish` still writes PNG. Running
`comic render`/`resume` again on a chapter published from this route would
put PNGs back beside the WebP files.

### Sound effects (Photoshop route only)

`comic ps sfx` crops every region the review dropped; the agent writes
`photoshop/sfx_response.json` naming only the SFX to replace; `comic ps build`
erases those with Content-Aware Fill and sets the replacement in a group
"SFX". The pipeline itself still never touches SFX.

- **Difficult SFX get a note, not a fight** (the operator, 2026-10-15): an
  SFX that is hard to erase, translate or even read is left as drawn, and an
  item with `kind: note`, `text` sets
  a small translator's note in empty space -- a gutter, the page margin, a
  blank panel corner, never on the art beside the SFX (`photoshop/notes.py`
  finds the spot when the item has no `bbox`; a tall gutter takes it turned).
  Every *easy* SFX is still replaced; only on a page crowded with difficult
  ones is 50-70% of those enough.
- **Policy (the operator's):** translate every SFX that means something,
  short or long (STEP, HUG, BEEP, SLAM, PANT, TRUDGE, FLINCH), and interjections
  too (HUH? -> HẢ?, AH! -> A!, HAHA; the operator, 2026-11-09). Groans and
  strain sounds are always translated, by what the panel shows (the operator,
  2026-11-10): UGH/UHG -> HỪ / TRỜI Ạ (annoyed), Ư… / HỰ (pain, effort),
  Ọẹ (disgust); NGHH/NGH -> HỰ / Ư Ư / ƯM (straining, pain held in). Crying
  written as a word is translated too (the operator, 2026-11-10): SOB -> HỨC HỨC /
  NỨC NỞ, SNIFF -> SỤT SỊT, WAAH -> OA OA. Leave only bare crying noises that
  read the same in Vietnamese (HIC, HUU, UUU) and bare `?`/`!`. An SFX left
  untranslated -- or one too tangled with a character to erase cleanly -- stays
  **as drawn**; it is never erased without a replacement.
  CJK SFX go to English first, Vietnamese only if that English is hard. Match the original's colour, outline and angle --
  an intended exception to the dialogue's one-ink rule.
- **Dropped regions are re-derived from the mask**, which reproduces the
  review's ids and boxes exactly (174 of 174 kept regions over three
  chapters), so a dropped id means the same lettering.
- **Ink and outline are read from structure, and ideally declared.** Every
  colour-statistics rule broke on real pages: a median over the fat mask
  turned black letters grey; a light hand in the ring flipped SQUEEZE; black
  letters on a black panel merged into it (THROB); the grey anti-alias edge
  passed for an outline (DRAG). Now the darkest and lightest colours are the
  candidates, anything joined to the zone edge is background, and the
  thicker of the two inside the mask is the ink -- right on 12 of 15 checked
  words. The 3 misses are all the same case: on a dark panel the white
  outline is drawn *thicker* than the black strokes. Since every SFX in this
  series (89 of 89) is black with a white outline, the profile says so:
  `fonts.yaml: sfx: {ink: dark}`. Other series default to `auto`.
- **When the detector's region is wrong for a word, give the item a `bbox`.**
  It may cover part of a word (FLINCH: only the H; YAWN: not the Y) or merge
  in marks beside it (DRAG: the "???"). `"letters": "colour"` finds the
  letters inside the box by colour; `"mask"` clips the detector mask to it.
- **Erase the letters plus their halo** (`SFX_HALO`), clipped to the box: a
  light outline left in the hole is smeared into a pale blob by every fill.
- **`"fill": "lama"`** erases one SFX with the local LaMa model instead of
  Content-Aware Fill, which samples the whole page and can copy a nearby
  line in (DRAG grew a dark rule; TAP smeared over a jaw).
- Pages are RGB from `load_page`; reading them as BGR swapped red and blue in
  SFX colours. Invisible on this series' black-and-white SFX, fixed anyway.
- **Fit the width, not the box.** Stacked diacritics make the Vietnamese
  taller than the original's capitals; fitting both sides set it at half size.
- Content-Aware Fill has been enough so far. Generative Fill is allowed by
  the operator where it is genuinely needed, but it uploads the page to
  Adobe's servers, so it stays off unless a page calls for it.
- **Size to one letter, not the word's box.** A staggered word (CHIRP
  stepping down) has a box twice a letter's height, and fitting to it set
  CHÍP at twice the original. `letter_height` is the median ink-blob height;
  Photoshop fits the word *without its diacritics* to it, so accents stand
  above the original's capital height as they would over any capital.
- More per-item controls, each from a real miss over ch.0-59: `parts`
  (a word the detector split -- erase every piece, nothing between them),
  `letters: whole` (take the rest of a letter the mask only grazed; a blob
  that runs off the search window is a panel, not a letter), `poly`
  (lettering on a slant beside more lettering -- phone messages), `halo`
  (motion-blurred letters), `angle` (staircase words measure as steep
  diagonals), `scale`/`offset`, `ink`/`colour` (a word that breaks the
  series rule, a gradient fill) and `font` (a spoken line lettered onto the
  art, set in the dialogue face).
- **Review dropped real lettering too**, not only SFX: bubbles, captions,
  half of a line the detector split into words (ch.0 "Cái IN gì- WORLD").
  An item with `kind: dialogue|caption|...` is set exactly as the pipeline
  sets that kind; `replaces` lists kept fragments it supersedes.
- **Other groups' watermarks and credit tags on story pages are erased**
  (the operator, 2026-10-09): an item with `erase_only: true` removes the
  lettering and sets nothing. Replace with "Raichi" (our watermark) or
  "Rồng nhỏ" (our group, for another group's logo) only when the operator
  asks; erasing completely is the preferred outcome (re-confirmed
  2026-10-11). Examples: a scanlator's tag at a page edge ("SWEET PURINSU
  SCANS | TUMBLR"), a translucent site block over the art ("WEB CHÍNH CHỦ:
  MEOMEOTEAM.SITE ..."). Detection misses most watermarks -- OCR the whole
  page for group names and site URLs before building. Whole credit pages
  are the operator's call.
- **What stays in English** (logos, the scanlator's notes, in-world signage;
  phone messages, notes to the reader and floating spoken lines are
  translated) is an everyday gate rule, so it lives in CLAUDE.md, "Front
  matter is not story content".
- **Lettering the detector never marked** (a scanlator's handwritten aside,
  the "AY?" of an "OKAY?" it cut short) has no mask to erase. Give the item
  a `bbox` with `letters: colour` -- for a `kind:` item too: the letters found
  by colour join the mask, so they are erased and fitted like detected text.
- Photoshop addresses a font whose PostScript name has spaces by the name
  with hyphens (`000-Clairvoyant-BB-[TeddyBear]`); `fonts.font_info` does
  the same, or `build` reports the face missing although it is installed.
- A page split mid-word between two source slices (ch.1, never re-cut)
  cannot take one replacement; such a word stays as drawn.
- `plan.py: refill_flat` is retired: it corrected the old whole-bubble fill,
  which no longer exists, and matching pixels by that colour could recolour
  art.

#### The SFX's look: the effect stack (2026-11-18)

`sfx_profile.read` reads the original as Photoshop effects, outward from the
letters' fill (`sfx.profile_core`), one 1-px ring at a time: up to **three
stacked strokes**, a **glow** (with Spread, and a colour that may change
along the word), a **drop shadow** with its direction, and a **fill** that is
flat, a linear gradient at any angle, radial, or texture. Over artwork the
word is read part by part against its own surroundings. The reading is then
redrawn over the original letters and compared with the page: that is its
`confidence`. At `PROFILE_MIN` (0.6) or above it is used (`SfxLayer.fx`);
below, the older single-ring reading (`sfx_style.effects`) stands.

The build script sets the whole stack in **one** `layerEffects` call (each
call replaces all effects): strokes in Photoshop's own multi-stroke list
(`frameFXMulti`), innermost on top, so a white-then-black outline is two
editable strokes; a one-colour glow as Outer Glow; a glow that changes colour
along the word as a **glow layer** behind the word (a copy of it as a Smart
Object, swollen by a stroke, an editable Gaussian Blur Smart Filter, a
gradient overlay) -- retyping the word means retyping it there too.

Known limits: a coloured word with no outline (a pink "STARTLED!") is not
found as letters, the same blind spot as the older reading -- it falls back;
letters thinner than ~3 px cannot be checked and fall back; a texture fill is
set flat with a note. Measured (2026-11-18): 32 of 55 SFX on Destined ch.50/60
read confidently, all correct by eye; 6 of 20 on Kimigazer ch.1 (thin
black-and-white hand lettering falls back). Tests: `tests/test_sfx_profile.py`.

#### Letters along a curve (2026-11-19)

A word whose letters bend, climb or swell (`sfx_path`: off a straight line
by 0.45 letter heights, turning 20 degrees, or growing 1.4x along the word)
is set **one text layer per letter** in a group: each on a curve fitted
through the original letters' centres, turned with it, as tall as the
original's letters at that point, spaced by its own width; the effect stack
sits on the group, so touching letters share one outline. A Vietnamese word
shorter than the original grows up to 25% and spreads up to half a letter
apart; one that would need letters under 60% of the original's size falls
back to the single straight layer. Only **one word on one line** qualifies --
evenly spaced letters, no jumps, no sharp turns, the curve within 0.3 letter
heights of them -- so captions of several lines, separate "TAP"s and burst
marks beside a word never chain into a zigzag. Measured: 2 of 153 Kimigazer
SFX (BASHFUL, WHOOSH) and 0 of 102 Destined SFX take a curve. A column that
bends keeps its letters upright. An item with an operator's `offset`, `scale`
or `parts` keeps its hand placement. Tests: `tests/test_sfx_path.py`.

#### The SFX bench: score a change before it ships (2026-11-19)

`python scripts/sfx_bench.py run` scores the SFX reading on 41 real SFX in
`tests/fixtures/sfx_bench/` (My Insatiable Demon, Destined, Kimigazer, Xiao
Gou, and the operator's three examples). Each case holds a crop of the
original, the detector mask and the SFX answer's measuring options, so
today's `measure` + `profile_core` + `sfx_profile.read` + `sfx_path` run on it
as a PSD build would. `cases.yaml` labels by eye what a letterer would
recreate: fill (kind and colour), outlines inner to outer, glow, shadow,
curve. Per case it prints the facts got wrong, the colour error, the redraw
check and, for a curve, how far the letters sit from it.

`tests/test_sfx_bench.py` fails when any case gets worse than
`baseline.json`; after a change that improves cases, run
`python scripts/sfx_bench.py run --accept` to raise the baseline.
`--sheet PATH` writes source | letters found | redraw, with the labelled and
the read look, for the operator to rate. Add a case with
`python scripts/sfx_bench.py capture SERIES CH pNNN_rNN NAME`, then label it
in `cases.yaml` -- capture **before** the chapter's workspace is cleaned up.

What it found and fixed the same day (9 -> 20 of 41 cases fully right):

- **Black letters read as white letters.** `_letter_colours` called the
  thicker colour the ink, and a white outline drawn wider than the strokes
  (GRIN, CREAK, 嘘) won. The ink is now the colour that meets the background
  *less* -- the outline lies between ink and art -- with a colour of few
  pixels taken as counters (the hole of an O) and thickness only as the
  tie-break. 31 of 36 ink colours right, thickness alone 23.
- **Solid letters read as texture** (then set plain with a note) from a few
  specks caught in the fill: texture now needs 15% of the fill far off its
  colour (`TEXTURE_SHARE`; solid fills had up to 9%, hatching 23%).
- **The white outline on a white page was dropped** by the effect reading --
  it draws nothing on the page, so the rings cannot see it -- while the older
  reading kept it. `sfx.read_profile` passes the letter finder's outline
  colour to `sfx_profile.read`, which keeps it at the clearance the art
  leaves around the letters.

Still open (the bench names them): coloured letters that are neither the
darkest nor the lightest colour (blue, pink, orange words; a grey fill inside
a black outline) are not found as letters; a coloured outline around dark
letters on a white page (cyan, green) is missed for the same reason; curves
the letters clearly follow but the finder cut short (LANDING, ANGRY~, the
ribbon).

### Watermarks that cannot be erased: cover them with our logo

A translucent watermark laid over linework (Kimigazer's rainbow + eggplant,
16 pages over ch.1-4) has no clean erase: LaMa removes it together with the
lines and tone under it (hands, bags, a black wedge vanished). Erase where
the art underneath is plain (`erase_only`, `letters: area`, `fill: lama`, a
`bbox` found from the watermark's saturated colour); where erasing destroys
art, cover it with the Rồng Nhỏ logo instead (the operator, 2026-10-22):
list the boxes in `photoshop/logo_stamps.json` and run
`python scripts/stamp_logo.py --series NAME -c N` **after** `comic ps build`
and before `comic ps publish` -- a rebuild overwrites the stamped preview.
The colourful watermark on a black-and-white page is found by saturation
(HSV S > 60 for the seed, > 22 for the box).
