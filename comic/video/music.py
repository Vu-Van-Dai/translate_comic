"""The music library: what is licensed, its tempo and beats, and the cut.

Tracks live in ``assets/music`` with ``library.yaml`` naming each one's
licence, credit line and moods. Only tracks the operator may use go in
there -- never commercial songs, which belong over the silent version in the
TikTok app instead.

Beats come from librosa and are cached beside the tracks
(``.analysis/<id>.json``), so a track is analysed once.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from comic.paths import project_root


def music_dir() -> Path:
    return project_root() / "assets" / "music"


def ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    # winget installs per-user and only new shells see the PATH change.
    found = sorted((Path.home() / "AppData/Local/Microsoft/WinGet/Packages").glob("Gyan.FFmpeg*/*/bin/ffmpeg.exe"))
    if found:
        return str(found[-1])
    raise FileNotFoundError("ffmpeg not found -- winget install Gyan.FFmpeg")


@dataclass
class Track:
    id: str
    file: str
    title: str
    artist: str = ""
    license: str = ""
    credit: str | None = None
    source: str = ""
    moods: list[str] = field(default_factory=list)

    @property
    def path(self) -> Path:
        return music_dir() / self.file


def library() -> dict[str, Track]:
    f = music_dir() / "library.yaml"
    if not f.exists():
        return {}
    data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    known = Track.__dataclass_fields__
    return {t["id"]: Track(**{k: v for k, v in t.items() if k in known}) for t in data.get("tracks", [])}


def analyse(track: Track) -> dict:
    """Duration, tempo and beat times (seconds), cached."""
    cache = music_dir() / ".analysis" / f"{track.id}.json"
    if cache.exists() and cache.stat().st_mtime >= track.path.stat().st_mtime:
        return json.loads(cache.read_text(encoding="utf-8"))
    import librosa
    import numpy as np

    # Decode through FFmpeg: TikTok serves AAC under an .mp3 name, which
    # libsndfile refuses.
    raw = subprocess.run([ffmpeg(), "-v", "error", "-i", str(track.path), "-ac", "1", "-ar", "22050",
                          "-f", "f32le", "-"], capture_output=True, check=True).stdout
    y, sr = np.frombuffer(raw, np.float32).copy(), 22050
    tempo, beats = librosa.beat.beat_track(y=y, sr=sr)
    rms = librosa.feature.rms(y=y)[0]
    # Loudness per second, so the agent can start where the track opens up.
    per_sec = [round(float(c.mean()), 4) for c in np.array_split(rms, max(1, int(len(y) / sr)))]
    out = {
        "duration": round(len(y) / sr, 2),
        "bpm": round(float(np.atleast_1d(tempo)[0]), 1),
        "beats": [round(float(t), 3) for t in librosa.frames_to_time(beats, sr=sr)],
        "energy": per_sec,
    }
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(out), encoding="utf-8")
    return out


#: Bump when ``structure`` changes, so cached results are recomputed.
STRUCTURE_VERSION = 1
#: About one section per this many seconds of track (verse, chorus, drop ...).
SECTION_SECONDS = 18.0


def _decode(track: Track):
    import numpy as np

    raw = subprocess.run([ffmpeg(), "-v", "error", "-i", str(track.path), "-ac", "1", "-ar", "22050",
                          "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).copy(), 22050


def structure(track: Track) -> dict:
    """The track's shape for editing (cached with ``analyse``, 2026-11-23).

    - ``bars``: bar starts (every 4th beat, phased on the beat that hits
      hardest on average -- the downbeat);
    - ``beat_strength``: onset strength at each beat, 0..1 (a cut or a punch
      lands best on a strong one);
    - ``sections``: [start, end, energy 0..1] -- the track cut into parts of
      similar timbre and harmony (``librosa.segment.agglomerative`` on
      beat-synchronous MFCC + chroma), each boundary moved to the nearest bar.
      Edits cut faster where the energy is high and hold where it is low, and
      mark a section change with a stronger transition.
    """
    info = analyse(track)
    got = info.get("structure")
    if got and got.get("v") == STRUCTURE_VERSION:
        return got
    import librosa
    import numpy as np

    y, sr = _decode(track)
    beats_t = np.array(info.get("beats") or [], float)
    out = {"v": STRUCTURE_VERSION, "bars": [], "beat_strength": [], "sections": []}
    if len(beats_t) >= 8:
        onset = librosa.onset.onset_strength(y=y, sr=sr)
        frames = np.clip(librosa.time_to_frames(beats_t, sr=sr), 0, len(onset) - 1)
        st = onset[frames]
        st = st / (np.percentile(st, 95) + 1e-9)
        phase = int(np.argmax([st[p::4].mean() for p in range(4)]))
        out["bars"] = [round(float(t), 3) for t in beats_t[phase::4]]
        out["beat_strength"] = [round(float(min(1.0, v)), 3) for v in st]
        # Sections over beat-synchronous features.
        mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=13)
        chroma = librosa.feature.chroma_cqt(y=y, sr=sr)
        feats = np.vstack([librosa.util.normalize(mfcc, axis=1), chroma])
        sync = librosa.util.sync(feats, frames)
        dur = float(info["duration"])
        k = int(max(2, min(len(beats_t) // 8, round(dur / SECTION_SECONDS))))
        bounds = librosa.segment.agglomerative(sync, k)
        starts = sorted({0.0} | {float(beats_t[min(b, len(beats_t) - 1)]) for b in bounds if b > 0})
        bars = np.array(out["bars"]) if out["bars"] else beats_t
        starts = sorted({0.0} | {float(bars[np.argmin(np.abs(bars - s))]) for s in starts[1:]})
        rms = librosa.feature.rms(y=y)[0]
        rt = librosa.frames_to_time(np.arange(len(rms)), sr=sr)
        lo, hi = np.percentile(rms, 10), np.percentile(rms, 95)
        ends = starts[1:] + [dur]
        for a, b in zip(starts, ends):
            if b - a < 1.0:
                continue
            e = float(np.mean(rms[(rt >= a) & (rt < b)])) if ((rt >= a) & (rt < b)).any() else 0.0
            out["sections"].append([round(a, 3), round(b, 3), round(float(np.clip((e - lo) / (hi - lo + 1e-9), 0, 1)), 3)])
    info["structure"] = out
    cache = music_dir() / ".analysis" / f"{track.id}.json"
    cache.write_text(json.dumps(info), encoding="utf-8")
    return out


def section_at(sections: list, t: float) -> tuple[int, float]:
    """(section index, its energy) at track time ``t``; (0, 0.5) when unknown."""
    for i, (a, b, e) in enumerate(sections):
        if a <= t < b:
            return i, e
    return (len(sections) - 1, sections[-1][2]) if sections else (0, 0.5)


def snap_cuts(durations: list[float], beats: list[float], start: float, tolerance: float = 0.25) -> list[float]:
    """Shot lengths moved so each cut lands on a beat of the track.

    ``beats`` are track times; the video starts at ``start``. A cut moves to
    the nearest beat within ``tolerance`` of the shot's own length; the
    total length is kept within a frame of the original.
    """
    if not beats:
        return list(durations)
    rel = [b - start for b in beats if b > start]
    cuts, t = [], 0.0
    for d in durations[:-1]:
        t += d
        near = min(rel, key=lambda b: abs(b - t), default=t)
        cuts.append(near if abs(near - t) <= tolerance * d else t)
    total = sum(durations)
    bounds = [0.0] + cuts + [total]
    snapped = [round(b - a, 3) for a, b in zip(bounds, bounds[1:])]
    # A snap must never collapse a shot.
    if min(snapped) < 0.3:
        return list(durations)
    return snapped


def prepare_audio(track: Track, start: float, seconds: float, out: Path, fade_out: float = 1.5) -> Path:
    """The track's section for the video: trimmed, faded, loudness-matched."""
    out.parent.mkdir(parents=True, exist_ok=True)
    flt = (f"afade=t=in:st=0:d=0.4,afade=t=out:st={max(0.0, seconds - fade_out):.2f}:d={fade_out},"
           "loudnorm=I=-14:TP=-1.5:LRA=11")
    subprocess.run([ffmpeg(), "-v", "error", "-y", "-ss", f"{start:.3f}", "-t", f"{seconds:.3f}",
                    "-i", str(track.path), "-af", flt, "-ar", "44100", "-ac", "2", str(out)], check=True)
    return out
