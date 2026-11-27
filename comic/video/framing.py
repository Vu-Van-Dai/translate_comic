"""What a shot must not lose: faces and speech bubbles, and where to put the frame.

The camera used to frame every image the same way (centred, or a 9:16 window
anchored 18% from the top) whatever was drawn in it, so a push-in could end
on a shoulder and a window could cut a face or a balloon in half. Like
Google's AutoFlip (and its Python port pyautoflip), framing is decided from
what is in the picture first, and the camera then moves between framings
that keep it:

- **faces**: an anime/manga face detector (``models/anime_face_v1.4_s.onnx``,
  deepghs/anime_face_detection, MIT, YOLOv8 exported to ONNX, F1 0.95), run
  with onnxruntime on the CPU -- a narrow tool, it only says where faces are;
- **speech bubbles**: the pipeline's own bubble model (``vision.bubbles``);
- with no face found, the art's **ink mass** (edge density) stands in, so a
  window still sits on the drawing rather than on empty paper.

``window`` scores every placement of a frame of a given size: whole faces
inside count for it, a face or a balloon cut by the frame's edge counts hard
against it (a balloon wholly in or wholly out is fine -- empty balloons are
often better left out). Results are cached per image file.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np

FACE_MODEL = "anime_face_v1.4_s.onnx"
#: The model card's F1-optimal threshold for v1.4_s.
FACE_THRESHOLD = 0.307
FACE_INPUT = 640
NMS_IOU = 0.5
THREADS = 2                 # stay inside the CPU limit when frames render alongside


@dataclass
class Box:
    x1: float
    y1: float
    x2: float
    y2: float
    score: float = 1.0

    @property
    def w(self) -> float:
        return self.x2 - self.x1

    @property
    def h(self) -> float:
        return self.y2 - self.y1

    @property
    def area(self) -> float:
        return max(0.0, self.w) * max(0.0, self.h)

    @property
    def centre(self) -> tuple[float, float]:
        return (self.x1 + self.x2) / 2, (self.y1 + self.y2) / 2

    def shifted(self, dx: float, dy: float) -> "Box":
        return Box(self.x1 + dx, self.y1 + dy, self.x2 + dx, self.y2 + dy, self.score)

    def clipped(self, w: float, h: float) -> "Box | None":
        b = Box(max(0.0, self.x1), max(0.0, self.y1), min(w, self.x2), min(h, self.y2), self.score)
        return b if b.w > 4 and b.h > 4 else None


@dataclass
class Subjects:
    """What is in one image (its pixel coordinates)."""

    size: tuple[int, int]
    faces: list[Box] = field(default_factory=list)
    bubbles: list[Box] = field(default_factory=list)
    #: Centre of the drawing's ink (edge density), the fallback focus.
    mass: tuple[float, float] = (0.0, 0.0)

    def within(self, x1: int, y1: int, x2: int, y2: int) -> "Subjects":
        """The same subjects in the coordinates of a crop, clipped to it."""
        w, h = x2 - x1, y2 - y1

        def move(bs: list[Box]) -> list[Box]:
            out = []
            for b in bs:
                c = b.shifted(-x1, -y1).clipped(w, h)
                # A face mostly outside the crop is not this shot's face.
                if c is not None and c.area >= 0.5 * b.area:
                    out.append(c)
            return out

        mx = min(max(self.mass[0] - x1, 0), w)
        my = min(max(self.mass[1] - y1, 0), h)
        return Subjects((w, h), move(self.faces), move(self.bubbles), (mx, my))

    @property
    def focus(self) -> tuple[float, float]:
        """Where a push-in should end: the largest face's upper middle (eyes),
        else the ink's centre."""
        if self.faces:
            f = max(self.faces, key=lambda b: b.area * b.score)
            return f.centre[0], f.y1 + 0.45 * f.h
        return self.mass


# -- detection ----------------------------------------------------------------

def _model_path() -> Path:
    from comic.paths import project_root

    return project_root() / "models" / FACE_MODEL


@lru_cache(maxsize=1)
def _session():
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = THREADS
    return ort.InferenceSession(str(_model_path()), opts, providers=["CPUExecutionProvider"])


def _nms(boxes: np.ndarray, scores: np.ndarray, iou: float) -> list[int]:
    order = scores.argsort()[::-1]
    keep = []
    while len(order):
        i = order[0]
        keep.append(int(i))
        xx1 = np.maximum(boxes[i, 0], boxes[order[1:], 0])
        yy1 = np.maximum(boxes[i, 1], boxes[order[1:], 1])
        xx2 = np.minimum(boxes[i, 2], boxes[order[1:], 2])
        yy2 = np.minimum(boxes[i, 3], boxes[order[1:], 3])
        inter = np.clip(xx2 - xx1, 0, None) * np.clip(yy2 - yy1, 0, None)
        area = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
        ratio = inter / (area[i] + area[order[1:]] - inter + 1e-6)
        order = order[1:][ratio < iou]
    return keep


def detect_faces(image: np.ndarray, threshold: float = FACE_THRESHOLD) -> list[Box]:
    """Faces in an RGB image, as boxes in its pixels. [] without the model."""
    if not _model_path().exists():
        return []
    import cv2

    h, w = image.shape[:2]
    k = FACE_INPUT / max(h, w)
    nh, nw = max(32, round(h * k / 32) * 32), max(32, round(w * k / 32) * 32)
    resized = cv2.resize(image[..., :3], (nw, nh), interpolation=cv2.INTER_AREA)
    x = resized.astype(np.float32).transpose(2, 0, 1)[None] / 255.0
    out = _session().run(None, {"images": x})[0][0]          # (5, anchors)
    if out.shape[0] != 5:
        out = out.T
    cx, cy, bw, bh, score = out
    sel = score >= threshold
    if not sel.any():
        return []
    sx, sy = w / nw, h / nh
    boxes = np.stack([(cx - bw / 2) * sx, (cy - bh / 2) * sy, (cx + bw / 2) * sx, (cy + bh / 2) * sy], 1)[sel]
    scores = score[sel]
    return [Box(*map(float, boxes[i]), float(scores[i])) for i in _nms(boxes, scores, NMS_IOU)]


def _bubbles(image: np.ndarray) -> list[Box]:
    try:
        from comic.vision.bubbles import bubble_masks

        masks = bubble_masks(image)
    except Exception:  # noqa: BLE001 - no model, no bubbles
        return []
    out = []
    for m in masks:
        ys, xs = np.nonzero(m)
        if len(xs):
            out.append(Box(float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1)))
    return out


def _mass(image: np.ndarray) -> tuple[float, float]:
    import cv2

    g = cv2.cvtColor(image[..., :3], cv2.COLOR_RGB2GRAY)
    small = cv2.resize(g, (max(1, g.shape[1] // 4), max(1, g.shape[0] // 4)), interpolation=cv2.INTER_AREA)
    edges = cv2.Canny(small, 60, 160).astype(np.float64)
    if edges.sum() == 0:
        return g.shape[1] / 2, g.shape[0] / 2
    ys, xs = np.nonzero(edges)
    return float(np.median(xs) * 4 + 2), float(np.median(ys) * 4 + 2)


def _cache_dir() -> Path:
    from comic.paths import project_root

    d = project_root() / "workspace" / "_cache" / "video_subjects"
    d.mkdir(parents=True, exist_ok=True)
    return d


def subjects(path: Path, bubbles: bool = True) -> Subjects:
    """Faces, bubbles and ink centre of an image file, cached by its content."""
    from PIL import Image

    path = Path(path)
    st = path.stat()
    key = hashlib.sha1(f"{path.resolve()}|{st.st_size}|{st.st_mtime_ns}|{bubbles}|{FACE_MODEL}".encode()).hexdigest()
    cache = _cache_dir() / f"{key}.json"
    if cache.exists():
        d = json.loads(cache.read_text(encoding="utf-8"))
        return Subjects(tuple(d["size"]), [Box(**b) for b in d["faces"]], [Box(**b) for b in d["bubbles"]],
                        tuple(d["mass"]))
    with Image.open(path) as im:
        image = np.asarray(im.convert("RGB"))
    s = Subjects((image.shape[1], image.shape[0]), detect_faces(image),
                 _bubbles(image) if bubbles else [], _mass(image))
    cache.write_text(json.dumps({"size": s.size, "faces": [asdict(b) for b in s.faces],
                                 "bubbles": [asdict(b) for b in s.bubbles], "mass": s.mass}), encoding="utf-8")
    return s


# -- framing --------------------------------------------------------------------

#: Weights of the window score (whole face in, face cut, balloon cut).
FACE_IN, FACE_CUT, BUBBLE_CUT = 3.0, 6.0, 1.5


def _cut(b: Box, x1: float, y1: float, x2: float, y2: float) -> tuple[float, float]:
    """(share of ``b`` inside the window, whether the window cuts it)."""
    ix = max(0.0, min(b.x2, x2) - max(b.x1, x1))
    iy = max(0.0, min(b.y2, y2) - max(b.y1, y1))
    share = ix * iy / max(b.area, 1e-6)
    return share, 0.02 < share < 0.98


def score_window(s: Subjects, x1: float, y1: float, w: float, h: float) -> float:
    """How well a frame at (x1, y1) of size w x h keeps what matters."""
    x2, y2 = x1 + w, y1 + h
    total = 0.0
    big = max((f.area for f in s.faces), default=1.0)
    for f in s.faces:
        share, cut = _cut(f, x1, y1, x2, y2)
        weight = 0.4 + 0.6 * f.area / big        # small background faces matter less
        total += FACE_IN * weight * (share >= 0.98) - FACE_CUT * weight * cut * share
    for b in s.bubbles:
        share, cut = _cut(b, x1, y1, x2, y2)
        total -= BUBBLE_CUT * cut * min(share, 1 - share) * 2
    # Tie-break: towards the focus (faces) or the ink.
    fx, fy = s.focus
    W, H = s.size
    total -= 0.5 * (abs(x1 + w / 2 - fx) / max(W, 1) + abs(y1 + h / 2 - fy) / max(H, 1))
    return total


def window(s: Subjects, w: float, h: float, steps: int = 24) -> tuple[float, float]:
    """The best top-left for a w x h frame inside the image ``s`` describes."""
    W, H = s.size
    w, h = min(w, W), min(h, H)
    xs = np.linspace(0, W - w, steps) if W - w > 1 else np.array([max(0.0, (W - w) / 2)])
    ys = np.linspace(0, H - h, steps) if H - h > 1 else np.array([max(0.0, (H - h) / 2)])
    best, at = -1e9, (float(xs[len(xs) // 2]), float(ys[len(ys) // 2]))
    for y in ys:
        for x in xs:
            sc = score_window(s, x, y, w, h)
            if sc > best + 1e-9:
                best, at = sc, (float(x), float(y))
    return at
