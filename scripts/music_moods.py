"""Measure every library track's arousal and CLAP mood reading (comic/video/mood.py).

usage: python scripts/music_moods.py [--only ID ...] [--threads 4]

Writes assets/music/.analysis/moods.json: {id: {"arousal": 0..1, "clap": {mood: p},
"features": {...}}}. Arousal is relative to the library (percentile ranks of
loudness, onset density, tempo and brightness), so re-run after adding many
tracks. The CLAP model (laion/clap-htsat-unfused, Apache-2.0) is fetched once
into the Hugging Face cache; ``laion/larger_clap_music`` is NOT used -- under
transformers 5.19 its text tower returns the same embedding for every prompt
(measured 2026-11-23: cosine 0.999 between "sad slow piano" and "a dog barking").
Tracks already measured are skipped unless --only names them.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from comic.console import setup_console  # noqa: E402
from comic.video import music as M  # noqa: E402
from comic.video.mood import MOODS, moods_file  # noqa: E402

CLAP_MODEL = "laion/clap-htsat-unfused"
PROMPTS = {
    "sad": ["a sad melancholic song", "a slow heartbreaking sad ballad", "sorrowful lonely music"],
    "emotional": ["an emotional moving song", "a bittersweet heartfelt ballad", "an epic emotional soundtrack"],
    "romantic": ["a romantic love song", "a soft sweet love song", "a dreamy romantic melody"],
    "cute": ["cute playful music", "a light cheerful kawaii pop song", "bubbly cute sounds"],
    "happy": ["a happy upbeat pop song", "cheerful feel-good music", "a bright sunny song"],
    "energetic": ["an energetic dance track with a heavy beat", "a hype EDM drop", "intense powerful rock music"],
    "tense": ["dark tense suspenseful music", "creepy ominous music", "a dramatic thriller soundtrack"],
    "funny": ["funny comedic music", "quirky silly meme music"],
    "chill": ["calm relaxing chill music", "a mellow lofi beat", "a soft acoustic chill song"],
}
assert list(PROMPTS) == MOODS


def decode(path: Path, sr: int) -> np.ndarray:
    raw = subprocess.run([M.ffmpeg(), "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).copy()


def features(track) -> dict:
    import librosa

    y = decode(track.path, 22050)
    info = M.analyse(track)
    onsets = librosa.onset.onset_detect(y=y, sr=22050, units="time")
    centroid = float(np.median(librosa.feature.spectral_centroid(y=y, sr=22050)))
    rms = float(np.mean(info.get("energy") or [0.0]))
    return {"rms": rms, "onsets": len(onsets) / max(1.0, info["duration"]), "bpm": float(info["bpm"] or 0.0),
            "centroid": centroid}


def main() -> int:
    setup_console()
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--threads", type=int, default=4)
    a = ap.parse_args()
    import torch
    from transformers import ClapModel, ClapProcessor

    torch.set_num_threads(a.threads)
    out_file = moods_file()
    data = json.loads(out_file.read_text(encoding="utf-8")) if out_file.exists() else {}
    lib = M.library()
    todo = [t for t in lib.values() if t.path.exists() and (t.id in (a.only or []) or (not a.only and t.id not in data))]
    print(f"{len(todo)} tracks to measure", flush=True)
    if todo:
        model = ClapModel.from_pretrained(CLAP_MODEL).eval()
        proc = ClapProcessor.from_pretrained(CLAP_MODEL)
        texts = [p for ps in PROMPTS.values() for p in ps]
        with torch.no_grad():
            te = model.get_text_features(**proc(text=texts, return_tensors="pt", padding=True)).pooler_output
            te = te / te.norm(dim=-1, keepdim=True)
        for i, t in enumerate(todo, 1):
            try:
                y = decode(t.path, 48000)
                n, w = len(y), 48000 * 10
                clips = [y[max(0, int(n * f) - w // 2): max(0, int(n * f) - w // 2) + w] for f in (0.3, 0.55, 0.8)]
                with torch.no_grad():
                    ae = model.get_audio_features(**proc(audio=clips, sampling_rate=48000, return_tensors="pt")).pooler_output
                    ae = ae / ae.norm(dim=-1, keepdim=True)
                sim = (ae @ te.T).mean(0).numpy() * 100
                scores, k = [], 0
                for ps in PROMPTS.values():
                    scores.append(float(np.mean(sim[k:k + len(ps)])))
                    k += len(ps)
                v = np.array(scores)
                p = np.exp(v - v.max())
                p /= p.sum()
                data[t.id] = {"clap": {m: round(float(x), 3) for m, x in zip(MOODS, p)}, "features": features(t)}
                top = sorted(data[t.id]["clap"].items(), key=lambda kv: -kv[1])[:2]
                print(f"[{i}/{len(todo)}] {t.title[:30]:30s} {top}", flush=True)
            except Exception as exc:  # noqa: BLE001 - one bad file must not stop the run
                print(f"[{i}/{len(todo)}] {t.id}: {exc}", flush=True)
            if i % 20 == 0:
                out_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    # Arousal: percentile ranks across the library.
    ids = [k for k, v in data.items() if "features" in v]
    if ids:
        def rank(key):
            vals = np.array([data[k]["features"][key] for k in ids], float)
            order = vals.argsort().argsort()
            return {k: float(r) / max(1, len(ids) - 1) for k, r in zip(ids, order)}
        r_rms, r_on, r_bpm, r_cen = rank("rms"), rank("onsets"), rank("bpm"), rank("centroid")
        for k in ids:
            data[k]["arousal"] = round(0.4 * r_rms[k] + 0.3 * r_on[k] + 0.15 * r_bpm[k] + 0.15 * r_cen[k], 3)
    out_file.write_text(json.dumps(data, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"wrote {out_file} ({len(data)} tracks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
