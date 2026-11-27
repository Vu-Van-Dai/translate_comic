# SFX recreation + typography upgrade -- Phase 1 research (2026-11-18)

The operator asked for a researched plan to upgrade the SFX recreation and the font
selection. The repos were cloned and read (code, not only READMEs); licenses checked.
Nothing here is built yet. The phases at the end are the proposed plan.

## 1. Where we are

`comic/photoshop/sfx_style.py` + `sfx.py` + `driver.py` (JSX through COM):

| Capability | Today |
|---|---|
| Fill colour | median of the glyph core |
| Strokes | one stroke + one "outer" ring (stroke or glow), found by ring-colour share |
| Drop shadow | fixed offset search (3-12 px), one direction |
| Gradient | top/bottom colours only |
| Glow | one colour, one size |
| Layout | one straight text layer per piece; split into <= 4 pieces by clustering; `vertical`, `slant`, `angle` |
| Deformation | none (no arc/wave, no per-letter rotation or scale) |
| Texture / brush fill | none |
| PSD structure | one text layer per piece with one effect set |

Each detector says "not present" unless sure -- right for the old goal (70-80 % look), but it
caps us at simple SFX. The three examples the operator sent fail for different reasons:

1. **噗—** (blue brush letter on a jagged white burst): measured in Phase 2, the letter has a
   white outline only (visible where the dash crosses the grey panel); the black line is the
   burst balloon, which is art. The double outline case is still the commonest loud manga SFX
   (white then black) and is what the old ring detector got wrong.
2. **嗄啊啊啊…** (black letters, white stroke, along a wavy purple ribbon): the ribbon is art
   and stays; the letters run along an **S-curve in two groups with per-letter rotation**.
   We can only set straight lines.
3. **生遠** (vertical, white distressed fill, soft glow going blue at the top to pink at the
   bottom): needs a **texture fill** and a **glow whose colour changes along the word** --
   which a Photoshop Outer Glow cannot do on its own (its gradient runs outward from the
   edge, not along the word).

## 2. What each project offers (read in code)

| Project | License | What is worth taking |
|---|---|---|
| **Pear** (k-omiq/Pear, Rust + Svelte, "Manga Typesetter") | **MIT** | The best source by far. `text-engine/src/sfx/`: **19 sound types** (Impact, Rumble, Slash, Explosion, Splash, Soft, Drip, Small, Glare, Pop, Silence, Shock, Whoosh, Stomp, Repeat, Bounce, Arc, Climb, Crunch) stored as data (path centre/angle/bend, letter scale, jitter); **auto pick** of a type from how the sound is spelt (voiced = heavy, ッ = sharp, ー = drag); text cut into **<= 4 groups, each on its own curve walked by arc length** (`path.rs`, `place.rs`); **shape kerning** by the ink between letters (`kern.rs`); mesh warp (homography / Catmull-Rom grid) applied to outlines, not pixels (`paint/warp.rs`). `paint/fx/`: Photoshop's full effect stack in Photoshop's compositing order -- **stacked strokes**, inner/outer glow (with gradient), inner shadow, gradient/pattern/colour overlay, satin, bevel, contours (`effects.rs`, 3.6k lines; distance-field strokes in `distance.rs`). Renders to raster; its PSD export is unfinished. |
| **TypoCOM** (Maditor/TypoCOM; Tauri port of TypoCore) | **MIT** | "FX Studio" in ExtendScript over **Windows COM -- exactly our transport**. Working ActionManager descriptors for stroke (solid or gradient), drop shadow, outer glow, gradient fill, and **reading the current layer's effects back** (`getFXData`) -- a copy/paste-style system. One bug to avoid: it writes extra strokes as `frameFX2`, `frameFX3`; Photoshop's real keys are the **`frameFXMulti` / `dropShadowMulti` / `gradientFillMulti` / `solidFillMulti` / `innerShadowMulti` lists** (confirmed in ag-psd's descriptor table). |
| **ag-psd** (Agamnentzar/ag-psd, JS) | **MIT** | Reads/writes PSD with **editable text layers, multiple effects of a kind, warp (`warpStyle`), text on path (`textPath`)**. The reference for descriptor names, and a possible Photoshop-free PSD writer for tests or for machines without Photoshop. |
| **TypeBubbleX** (XandeKK, Godot) | GPL-3 | Outlines, gradient, font manager/editor, curved text (in progress). Study only. |
| **ManhwaStudio** (Vasyanator, Python) | GPL-3 | Text **warp**, text-layout line, **clipping a text layer under art**, effects: stroke, blur, glow, gradient, reflection, shake; "bubbles with images for AI translation of SFX". Study only (GPL). |
| **BallonsTranslator** (dmMaze) | GPL-3 | Text **grid/mesh warp** with control points (`fontformat.py`), vertical scale/slant; uses **YuzuMarker.FontDetection** for font recognition. Study only. |
| **manga-image-translator** (zyddnys) | GPL-3 | Its OCR model **predicts foreground and background colour** per text line (`model_32px.py`: `fg_r/g/b`, `bg_r/g/b`) -- a learned answer to "what colour is the text / outline" that survives textures and lighting. Idea only. |
| **Lumina** (lumina-tl, Electron) | **MIT** | Auto text colour + slant at detection, per-layer typography; project = one `.lmi` zip with `project.json` + mask patches; every step editable. |
| **KŌMA Studio** (klaus-2) | **MIT** | A **dedicated SFX classifier + redraw workflow**, layered-PSD export, vertical text as a first-class mode; React UI + FastAPI sidecar. Workflow organisation, not effects. |
| **photo-editing-craft** (aipiratesMunich, agent skill) | **MIT** | Recipes + a **verify script that measures the result before saying "done"** -- the model for our self-check. |
| **YuzuMarker.FontDetection** | **MIT** | CJK font recognition + style extraction (ResNet, weights on Hugging Face). A narrow classifier, so it fits "the one rule". |
| **De-rendering Stylized Texts** (CyberAgentAILab, ICCV 2021) | **CC BY-NC 4.0** | Estimates fill / stroke / shadow / gradient parameters from a photo of text, then refines them by re-rendering and comparing. **Non-commercial license: use the method, not the code or weights.** |

The operator's list named "Pear", "TypeBubbleX", "ManhwaStudio", "TypoCore", "umina", "KŌMA
Studio": all found -- "umina" is **Lumina**; TypoCore itself is not public, its MIT port
**TypoCOM** is.

## 3. Techniques chosen

### 3.1 Reading the effect stack: distance profile + analysis by synthesis

We already know the original lettering's mask. Measure the colour of the page as a function
of **signed distance from the glyph** (distance transform), per direction:

- Inside the glyph: fill. Fit `colour = a + b*x + c*y` (linear gradient, any angle) and a
  radial model; keep the better one if it beats a flat fill clearly. High residual variance
  with a stable mean = **texture/brush fill**.
- Outside: the median Lab colour of each 1-px ring makes a **colour-vs-distance profile**.
  Split it into flat bands (= **strokes 1..3**, each with width and colour) and a decaying
  tail (= **glow**: colour, size, falloff). Measure the profile in 8 directions: a band
  that is wider on one side = **drop shadow** (angle and distance from the asymmetry,
  instead of today's fixed offset search).
- Colours by robust clustering in Lab per band, not by median of everything -- brush
  strokes and lighting no longer drag the answer.

Then **check by re-rendering** (De-rendering's idea, our code; Pear's effect order): draw
the estimated stack over the original glyph mask, compare with the page inside the effect
zone (Lab ΔE), and refine stroke widths / glow size / shadow offset by a small search.
The final error is stored as a **confidence**: below a threshold the SFX is flagged for the
operator instead of set wrongly -- the photo-editing-craft "verify before done" rule.

### 3.2 Writing it to Photoshop

- One `set layerEffects` call carrying **all** effects (never one call per effect -- each
  call replaces the previous effects; a known trap in Adobe's forums).
- Strokes, drop shadows, gradient/colour fills as the **`…Multi` lists**: up to 3 strokes,
  2 shadows, all editable in the Layer Style dialog.
- Outer Glow is single in Photoshop and its gradient runs outward. A glow that changes
  colour **along** the word (example 3) becomes a **glow underlay**: a copy of the text
  layer behind it, fill 0, a wide stroke + Gaussian blur, with a gradient overlay -- still
  editable.
- Texture fill: the original's own texture (cut from the cleaned/original page) as a
  **pattern or clipped raster layer** over the Vietnamese letters.
- Structure: `SFX p012_r03` group > one subgroup per letter group > text layers (+ the
  underlay and texture layers). Text stays editable.
- Port TypoCOM's descriptor builders and its read-back (`getFXData`), so a style the
  operator fixes by hand can be **read back and saved as a reusable preset** per series.

### 3.3 Letters on curves (example 2, vertical tab-indent)

- From the original: per-letter boxes (connected components / OCR char boxes), ordered
  along the reading; their centres, sizes and angles.
- Group them (<= 4, Pear's rule) and fit a smooth curve per group (Catmull-Rom through the
  centres). Vertical stacks and tab-indented slants are just straight or stepped paths.
- Lay the Vietnamese letters (or syllables, never splitting a syllable's diacritics) along
  each curve by arc length, with per-letter rotation = tangent, scale = the source letter's
  size, and Pear's **shape kerning** (port of `place.rs`, `kern.rs`, `path.rs`).
- In Photoshop: **one text layer per letter**, rotated and scaled, grouped -- editable and
  robust. Photoshop's own type-on-path is avoided (scripted text-on-path shifts on edit, per
  Adobe forum reports). A uniformly bent single word may use Photoshop's editable warp
  instead (`warpArc`, `warpFlag`, `warpWave`; `warpBend` from the fitted curve).

### 3.4 Fonts: a role vocabulary instead of five kinds

Today `fonts.yaml` styles 5 kinds (dialogue, thought, caption, narration, shout) and the
translate gate may add a `voice` (mood). 23 font files.

- **Roles** -- a closed vocabulary set at the translate gate per line, like `voices`:
  `speech`, `speech_offpanel` (outside balloons), `whisper`, `thought`, `shout`, `scream`,
  `angry`, `narration`, `caption_place_time`, `handwritten` (notes, letters), `phone`
  (messages, screens), `flashback` (memories, dreams), `sign` (in-world text),
  `sfx_small`, `sfx_impact`, `sfx_explosion`, `sfx_long`, `sfx_motion`, `sfx_glow`.
- **Series profile maps role -> style**: font, case, tracking, leading, italic or skew,
  stroke, colour, size scale, box treatment (e.g. flashback = sentence case, softer face,
  grey ink; phone = sans in a rounded box). Presets give defaults; a series overrides.
- **Font tags**, measured automatically from a rendered sample of every face: weight,
  width, roundness, stroke contrast, brush/handwriting, serif. A role asks for tags, and
  the series' palette picks among faces that have them -- so a font can change by context,
  not only its size.
- **Matching the source** (optional, helps SFX): measure the source letters' traits
  (stroke width, contrast, brushiness) and, for CJK, YuzuMarker's font family -> tags.
  Goal: readable and fitting, not a copy of the raw font.
- **Library**: grow the pool from Google Fonts faces whose metadata lists the
  `vietnamese` subset (display, handwriting) plus Vietnamised comic packs like the
  `000*-TB` family we already use. Every face still passes `coverage.py` and the
  advance-width check (`scripts/fix_font_advances.py`). Licenses recorded per face.
- SFX fonts are chosen by the sound type (Pear's 19 types + auto pick, adapted to
  Vietnamese spelling: RẦM, ĐÙNG = impact; lower-case soft sounds = soft), not by a
  separate system.

## 4. Proposed phases

| Phase | Content | Why this order |
|---|---|---|
| **2. Effect reading v2** | distance-profile analysis, 1-3 strokes, glow, directional shadow, any-angle and radial gradient, texture flag, Lab clustering; re-render check + confidence | Biggest visible gain (examples 1 and 3); everything later reads its output |
| **3. Photoshop writer v2** | one-call `…Multi` effects, glow underlay, texture layer, group structure, effect read-back -> series presets | Makes phase 2 show up in the PSD, editable |
| **4. Curved layout** | per-letter geometry from the source, <= 4 groups on curves, per-letter layers, shape kerning, editable warp for simple bends | Example 2 and every wavy/slanted SFX |
| **5. Typography v2** | role vocabulary at the translate gate, role -> style per series, font tags, larger Vietnamese-checked library, sound types for SFX fonts | Touches translation and every page; needs the operator's taste per series, so after the SFX core |
| **6. Benchmark + review** (runs alongside 2-5) | ~40 hard SFX from our chapters (the three examples included) with expected looks; a score per SFX (ΔE in the effect zone, placement error) and a side-by-side sheet; the operator rates a sample | Every phase is measured before it ships |

Licensing rule for the work: MIT code (Pear, TypoCOM, ag-psd, Lumina, KŌMA, YuzuMarker,
photo-editing-craft) may be ported with attribution in a `THIRD_PARTY.md`; GPL projects are
read for ideas only; De-rendering is ideas only (non-commercial).

## Sources

- Pear: https://github.com/k-omiq/Pear -- TypeBubbleX: https://github.com/XandeKK/TypeBubbleX
- manga-image-translator: https://github.com/zyddnys/manga-image-translator
- photo-editing-craft: https://github.com/aipiratesMunich/photo-editing-craft
- BallonsTranslator: https://github.com/dmMaze/BallonsTranslator
- ManhwaStudio: https://github.com/Vasyanator/ManhwaStudio -- TypoCOM: https://github.com/Maditor/TypoCOM
- Lumina: https://github.com/lumina-tl/lumina -- KŌMA Studio: https://github.com/klaus-2/koma-studio
- ag-psd: https://github.com/Agamnentzar/ag-psd
- YuzuMarker.FontDetection: https://github.com/JeffersonQin/YuzuMarker.FontDetection
- De-rendering Stylized Texts: https://github.com/CyberAgentAILab/derendering-text ,
  https://openaccess.thecvf.com/content/ICCV2021/html/Shimoda_De-Rendering_Stylized_Texts_ICCV_2021_paper.html
- Multiple layer effects by script (one call replaces the others):
  https://community.adobe.com/questions-712/add-multiple-layer-effects-by-action-manager-1131279
- Scripted type-on-path shifting on edit:
  https://community.adobe.com/questions-712/extendscript-bug-text-on-a-path-when-update-contents-1167992

## Progress

- 2026-11-18: Phases 2 + 3 done -- `comic/photoshop/sfx_profile.py` (effect reading with a
  redraw check), `sfx.profile_core` / `profile_fx`, build script `sfxFx2` (frameFXMulti,
  gradient overlay, glow, shadow) and `glowUnderlay`; verified in Photoshop 2026 on synthetic
  cases; docs/photoshop.md "The SFX's look". Next: Phase 4 (letters on curves), then letter
  finding for coloured words without an outline.
- 2026-11-19: Phase 4 done -- `comic/photoshop/sfx_path.py` (letter cells, reading order, one-word
  guard, spline fit with heights) + `SfxLayer.path/chars` + build script `addSfxOnPath` (letter
  layers in a group, group-level effects, grow/spread/fallback). Verified in Photoshop on a
  synthetic wave and on Kimigazer ch.3 WHOOSH -> VÚT. Next: Phase 5 (typography roles + fonts);
  open item: letter finding for a coloured word without an outline.
- 2026-11-19: Phase 5 done -- 15 OFL Vietnamese faces added (`scripts/fetch_fonts.py`, licences in
  assets/fonts/licenses), 4 new roles as voices (offpanel, scream, flashback, sign), 11 SFX sound
  types (`sounds:` in voices.yaml, `SfxItem.sound`, `sfx_sound.pick` from the Vietnamese word),
  docs/lettering.md sections 2 and 8. Not done: automatic font tags (weight/roundness measured
  per face) and matching the source's letter style -- the role vocabulary + per-series overrides
  covered the operator's list without them.
- 2026-11-19: Phase 6 done -- `scripts/sfx_bench.py` + `tests/fixtures/sfx_bench/` (41 SFX:
  My Insatiable Demon, Destined, Kimigazer, Xiao Gou, the operator's three examples; labelled
  looks in `cases.yaml`, baseline guarded by `tests/test_sfx_bench.py`, `--sheet` for the
  operator's rating). It found three faults, fixed the same day (9 -> 20 cases fully right,
  structure 0.773 -> 0.871): ink/outline roles by background contact instead of thickness, solid
  fills no longer read as texture from a few specks, a white outline on a white page kept from
  the letter finder's colour. Open: coloured letters (neither darkest nor lightest) as letters,
  coloured outlines around dark letters, curves cut short. See docs/photoshop.md "The SFX bench".
