---
name: sfx-typography-upgrade
description: SFX recreation + font-role upgrade (2026-11-18/19): ALL 6 phases done; Phase 6 = scripts/sfx_bench.py (41 labelled SFX, baseline test); open items listed
metadata:
  type: project
---

User (2026-11-18): upgrade SFX recreation and font selection in phases; may reuse open-source code.
Phase 1 (research) done; Phases 2+3 DONE 2026-11-18 (sfx_profile.py, fx block, frameFXMulti writer, glow underlay); Phase 4 DONE 2026-11-19 (sfx_path.py, per-letter layers on a curve, group effects; 461 tests); Phase 5 DONE 2026-11-19 (15 fonts, roles offpanel/scream/flashback/sign, 11 SFX sound types + auto-pick; docs/lettering.md 2+8); Phase 6 DONE 2026-11-19 (scripts/sfx_bench.py, fixtures tests/fixtures/sfx_bench, tests/test_sfx_bench.py guards baseline; fixed ink/outline roles by background contact, texture needs 15% off-colour, hidden white outline kept via sfx.read_profile; 9->20/41 fully right; sheet workspace/_logs/sfx_bench_sheet.png for user rating; OPEN: coloured letters not darkest/lightest, coloured outline round dark letters, curves cut short) -> `docs/research/sfx-typography-2026-11-18.md`. Proposed next: 2 effect reading v2
(distance profile, 1-3 strokes, glow, directional shadow, gradient, texture, re-render check + confidence),
3 PS writer v2 (frameFXMulti/dropShadowMulti lists in ONE set call, glow underlay, texture layer, read-back presets),
4 curved per-letter layout (port Pear sfx/path,place,kern), 5 typography roles + font tags + larger VN-checked library,
6 benchmark of ~40 hard SFX alongside.

**Why:** current JSX route finds 1 stroke + 1 ring, straight layers only; user's examples (噗— double stroke,
嗄啊啊 ribbon curve, 生遠 texture + vertical colour glow) fail.
**How to apply:** MIT code may be ported with attribution (Pear, TypoCOM, ag-psd, Lumina, KŌMA, YuzuMarker);
GPL repos MAY be used too (user 11-18: private project, never published); derendering-text is CC BY-NC (ideas only). Repos cloned in session scratchpad (temporary).
User rating 2026-11-22: overall good, ~10% at 3.5/5, ~10% at 4.3/5 (faults noted in tests/fixtures/sfx_bench/cases.yaml header). User left further work to me; I STOPPED the SFX research there (coloured-letter gap deferred) and went back to translation + PSD review. Resume the gap only if the user asks or real PSD reviews show it.
After any change to sfx.py / sfx_profile.py / sfx_path.py run `python scripts/sfx_bench.py run`; `--accept` only when cases improved. Capture new hard cases BEFORE finish_chapter deletes the workspace.
Related: [[sfx-replicate-style]], [[dialogue-fonts]].
