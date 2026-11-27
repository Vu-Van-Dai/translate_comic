"""The SFX benchmark (scripts/sfx_bench.py) must not get worse than its baseline.

A change to how SFX are measured or read (photoshop/sfx.py, sfx_profile.py,
sfx_path.py) is scored on ~40 real SFX with labelled looks. When a change
makes a case better, run ``python scripts/sfx_bench.py run --accept`` to
raise the baseline; when this fails, the message names the cases it broke.
"""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "tests" / "fixtures" / "sfx_bench"

pytestmark = pytest.mark.skipif(not (BENCH / "baseline.json").exists(), reason="no SFX bench baseline")


def _bench():
    spec = importlib.util.spec_from_file_location("sfx_bench", ROOT / "scripts" / "sfx_bench.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_no_sfx_bench_case_got_worse():
    bench = _bench()
    cases = bench._load_cases()
    assert len(cases) >= 40
    now = {c["name"]: bench.score(c) for c in cases}
    base = json.loads((BENCH / "baseline.json").read_text(encoding="utf-8"))
    bad = bench._regressions(now, base)
    assert not bad, "SFX bench regressions:\n" + "\n".join(bad)
