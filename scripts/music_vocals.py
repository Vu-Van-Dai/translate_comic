"""Is there singing in a track?  Prints an AudioSet reading per track, so the
instrumental ones can be tagged ``instrumental`` in assets/music/library.yaml
(``mood.pick`` prefers a sung song over an instrumental that fits as well --
the operator, 2026-11-26).

    python scripts/music_vocals.py                 # every trending track
    python scripts/music_vocals.py tt_x_123 tt_y_4 # only these

Model: MIT/ast-finetuned-audioset-10-10-0.4593 (AudioSet classes Singing,
Rapping, Vocal music, ...), three 10 s windows per track. Measured over the
library: instrumentals read 0.00-0.01, sung pop/K-pop 0.02 and up. Check the
borderline ones by ear before tagging -- a violin line read 0.12. CLAP was
tried first and is useless here (it reads techno and a track titled
"(Instrumental)" as sung).
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from comic.console import setup_console  # noqa: E402
from comic.video import music as M  # noqa: E402

MODEL = "MIT/ast-finetuned-audioset-10-10-0.4593"
VOCAL = ("Singing", "Male singing", "Female singing", "Child singing", "Rapping", "Vocal music", "Choir",
         "Synthetic singing", "A capella")


def main() -> int:
    setup_console()
    import torch
    from transformers import ASTFeatureExtractor, ASTForAudioClassification

    from music_moods import decode

    torch.set_num_threads(4)
    fe = ASTFeatureExtractor.from_pretrained(MODEL)
    model = ASTForAudioClassification.from_pretrained(MODEL).eval()
    labels = model.config.id2label
    vox = [i for i, name in labels.items() if name in VOCAL]
    lib = M.library()
    ids = sys.argv[1:] or [t.id for t in lib.values() if t.path.exists() and t.id.startswith("tt_")]
    rows = []
    for tid in ids:
        t = lib[tid]
        y = decode(t.path, 16000)
        d = len(y) / 16000
        starts = [d * f for f in (0.15, 0.45, 0.75)] if d > 15 else [0.0]
        clips = [y[int(s * 16000): int(s * 16000) + 160000] for s in starts]
        with torch.no_grad():
            p = torch.sigmoid(model(**fe(clips, sampling_rate=16000, return_tensors="pt")).logits).numpy()
        rows.append((float(p[:, vox].max()), t))
    for v, t in sorted(rows, key=lambda r: r[0]):
        mark = "instrumental?" if v <= 0.01 else ""
        tagged = "[tagged]" if "instrumental" in t.moods else ""
        print(f"{v:.2f} {t.id:50s} {t.title[:34]:34s} {mark} {tagged}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
