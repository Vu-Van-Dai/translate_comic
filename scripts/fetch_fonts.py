"""Download open-licence (OFL) Google Fonts families into assets/fonts/, with their licences.

usage: python scripts/fetch_fonts.py "Potta One" "Dela Gothic One" ...

Each family's METADATA.pb in github.com/google/fonts names its files; every
file is downloaded into assets/fonts/ and the family's OFL.txt into
assets/fonts/licenses/<Family>.txt. A family without the ``vietnamese``
subset is refused: Vietnamese is what every face here is for. A downloaded
face still has to pass ``comic.typesetting.coverage`` before a style may use
it (the subset list is the foundry's claim; the gate measures).
"""

from __future__ import annotations

import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FONTS = ROOT / "assets" / "fonts"
BASE = "https://raw.githubusercontent.com/google/fonts/main"


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "comic-translator-font-fetch"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def fetch(family: str) -> list[Path]:
    slug = re.sub(r"[^a-z0-9]", "", family.lower())
    for licence in ("ofl", "apache", "ufl"):
        try:
            meta = _get(f"{BASE}/{licence}/{slug}/METADATA.pb").decode("utf-8")
            break
        except Exception:  # noqa: BLE001 - try the next licence folder
            meta = None
    if meta is None:
        raise SystemExit(f"x {family}: not found in google/fonts")
    if 'subsets: "vietnamese"' not in meta:
        raise SystemExit(f"x {family}: no vietnamese subset -- refused")
    files = re.findall(r'filename: "([^"]+)"', meta)
    out = []
    for name in files:
        dst = FONTS / name
        if not dst.exists():
            dst.write_bytes(_get(f"{BASE}/{licence}/{slug}/{name}"))
        out.append(dst)
    lic_dir = FONTS / "licenses"
    lic_dir.mkdir(exist_ok=True)
    for lic_name in ("OFL.txt", "LICENSE.txt", "UFL.txt"):
        try:
            (lic_dir / f"{family}.txt").write_bytes(_get(f"{BASE}/{licence}/{slug}/{lic_name}"))
            break
        except Exception:  # noqa: BLE001
            continue
    return out


if __name__ == "__main__":
    for fam in sys.argv[1:]:
        got = fetch(fam)
        print(f"+ {fam}: {', '.join(p.name for p in got)}")
