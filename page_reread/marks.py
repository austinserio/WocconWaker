"""Local raised-mark detector (prototype): find the small marks above a line of type and say
which mark each one is, without a large model.

Strip readers (Opus, and local VLMs even more) get the letters right but blur small marks, e.g.
Speck's stress tick stacked over a length dot (``'·``), which they read as a plain tick. The
scan does hold the difference: at 600 dpi the stacked mark is a taller blob reaching into the
letter zone (or a tick plus a separate dot under it). This module:

1. splits a strip image into text lines (row ink profile);
2. finds each line's letter zone (baseline, x-height) and the small ink shapes above it;
3. groups shapes that belong to one mark (a tick and its dot);
4. measures each group (height, width, position relative to the x-height, pieces);
5. pairs groups in order with the marks a reader wrote on that line, giving labelled examples
   for a tiny classifier (k-nearest neighbours on standardized features).

Prototype: validated on Speck 1934 only. See docs/LOCAL_READER_PLAN.md.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

# Mark tokens as readers write them (Speck sheet); order matters for the regex.
MARK_RE = re.compile(r"·'|'·|''|'|ʾ|ʿ|·")
MARK_CLASS = {"·'": "stack", "'·": "stack", "''": "dtick", "'": "tick", "ʾ": "rcomma", "ʿ": "lcomma", "·": "dot"}
FEATURES = ("rel_top", "rel_bottom", "rel_h", "rel_w", "fill", "pieces", "rel_area", "lower_piece", "mass_y", "mass_x", "top_half", "lean", "bulge")


def text_marks(line: str) -> List[str]:
    """Mark classes on a transcribed line, left to right."""
    line = line.replace("[cut]", "").replace("[?]", "")
    return [MARK_CLASS[m.group()] for m in MARK_RE.finditer(line)]


@dataclass
class Group:
    x0: int
    x1: int
    top: int
    bottom: int
    area: int
    pieces: int
    lower_piece: float  # 1 if a separate small piece sits under another (tick over dot), else 0
    feats: Dict[str, float]


def _components(ink: np.ndarray):
    from scipy import ndimage

    lab, n = ndimage.label(ink, structure=np.ones((3, 3), dtype=int))
    out = []
    for i, sl in enumerate(ndimage.find_objects(lab), 1):
        if sl is None:
            continue
        ys, xs = sl
        area = int((lab[sl] == i).sum())
        out.append((xs.start, xs.stop, ys.start, ys.stop, area))
    return out


def line_bands(ink: np.ndarray) -> List[Tuple[int, int]]:
    """Row ranges of text lines. Small bands (raised marks alone) join the line below."""
    prof = ink.sum(axis=1)
    on = prof > max(2, int(0.002 * ink.shape[1]))
    bands, start = [], None
    for y, v in enumerate(on):
        if v and start is None:
            start = y
        elif not v and start is not None:
            bands.append([start, y])
            start = None
    if start is not None:
        bands.append([start, len(on)])
    if not bands:
        return []
    med = float(np.median([b[1] - b[0] for b in bands]))
    merged: List[List[int]] = []
    pending = None
    for b in bands:
        if pending is not None:
            b = [pending[0], b[1]]
            pending = None
        if b[1] - b[0] < 0.45 * med:
            pending = b  # a thin band of marks: attach to the next line
            continue
        if merged and b[0] - merged[-1][1] < 0.12 * med:
            merged[-1][1] = b[1]
        else:
            merged.append(b)
    if pending is not None and merged:
        merged[-1][1] = pending[1]
    merged = [[a, b] for a, b in merged if b - a >= 0.45 * med]
    # Split bands that hold two lines (a Catawba line touching its gloss line) at the faintest row.
    heights = sorted(b - a for a, b in merged)
    typical = heights[max(0, int(len(heights) * 0.35) - 1)] if heights else 0
    out: List[Tuple[int, int]] = []
    stack = list(reversed(merged))
    while stack:
        a, b = stack.pop()
        if typical and b - a > 1.55 * typical:
            lo, hi = a + int(0.3 * (b - a)), a + int(0.7 * (b - a))
            cut = lo + int(np.argmin(prof[lo:hi])) if hi > lo else (a + b) // 2
            stack.append((cut, b))
            stack.append((a, cut))
            continue
        out.append((a, b))
    return out


def line_marks(ink_line: np.ndarray) -> Tuple[List[Group], Optional[float]]:
    """Mark groups on one text line, left to right, and the line's x-height (px)."""
    comps = _components(ink_line)
    comps = [c for c in comps if c[4] >= 4]
    if len(comps) < 3:
        return [], None
    areas = np.array([c[4] for c in comps])
    big = [c for c in comps if c[4] >= np.percentile(areas, 45)]
    baseline = float(np.median([c[3] for c in big]))
    hs = np.array([c[3] - c[2] for c in big])
    body = [c for c in big if abs(c[3] - baseline) <= 0.2 * np.median(hs) and (c[3] - c[2]) <= np.percentile(hs, 60)]
    if not body:
        return [], None
    xtop = float(np.median([c[2] for c in body]))
    xh = max(4.0, baseline - xtop)
    med_area = float(np.median([c[4] for c in body]))
    stems = [c for c in comps if abs(c[2] - xtop) <= 0.3 * xh and c[3] >= baseline - 0.2 * xh]
    cands = []
    for c in comps:
        x0, x1, t, b, a = c
        if t > xtop + 0.45 * xh or b > xtop + 0.85 * xh or (b - t) > 1.15 * xh or a > 0.6 * med_area:
            continue  # not a small raised shape (letters, descenders)
        cx = (x0 + x1) / 2
        w, h = x1 - x0, b - t
        round_ = 0.6 <= w / max(1, h) <= 1.6
        over_stem = any(s[0] - 0.15 * xh <= cx <= s[1] + 0.35 * xh and s[1] - s[0] < 0.55 * xh for s in stems)
        if round_ and b <= xtop + 0.05 * xh and over_stem:
            continue  # an i-dot (or j-dot) above its stem
        cands.append(c)
    cands.sort()
    groups: List[List[Tuple]] = []
    for c in cands:
        if groups and c[0] - max(g[1] for g in groups[-1]) < 0.18 * xh:
            groups[-1].append(c)
        else:
            groups.append([c])
    out = []
    for g in groups:
        x0, x1 = min(c[0] for c in g), max(c[1] for c in g)
        top, bottom = min(c[2] for c in g), max(c[3] for c in g)
        area = sum(c[4] for c in g)
        piece_leans = []
        if len(g) > 1:
            from scipy import ndimage
            gx0, gx1 = min(c[0] for c in g), max(c[1] for c in g)
            gy0, gy1 = min(c[2] for c in g), max(c[3] for c in g)
            sub_lab, _ = ndimage.label(ink_line[gy0:gy1, gx0:gx1], structure=np.ones((3, 3), dtype=int))
            for k in range(1, sub_lab.max() + 1):
                qy, qx = np.nonzero(sub_lab == k)  # this piece's own pixels only
                if len(qx) >= 6:
                    piece_leans.append(float(np.corrcoef(qx, qy)[0, 1]) if qx.std() > 0 and qy.std() > 0 else 0.0)
        lower = 0.0
        if len(g) > 1:
            g2 = sorted(g, key=lambda c: c[2])
            lower = 1.0 if g2[-1][2] >= g2[0][3] - 0.05 * xh else 0.0
        w, h = x1 - x0, bottom - top
        patch = ink_line[top:bottom, x0:x1].astype(float)
        mass = patch.sum() or 1.0
        ys, xs = np.mgrid[0:max(1, h), 0:max(1, w)]
        mass_y = float((patch * ys).sum() / mass / max(1, h - 1))   # 0 = weight at top, 1 = at bottom
        mass_x = float((patch * xs).sum() / mass / max(1, w - 1))   # 0 = left, 1 = right
        top_half = float(patch[: max(1, h // 2)].sum() / mass)
        # Lean: correlation of x with y over the ink. Negative = top leans right (like / or a 9-comma
        # whose tail runs down-left); positive = top leans left (a mirrored 6-comma).
        t3 = max(1, h // 3)
        def _cx(sl):
            m = patch[sl].sum()
            return float((patch[sl] * xs[sl]).sum() / m / max(1, w - 1)) if m else 0.5
        # Which side the middle of the shape bulges to: ")" (ʾ) > 0, "(" (ʿ) < 0.
        bulge = _cx(slice(t3, h - t3)) - (_cx(slice(0, t3)) + _cx(slice(h - t3, h))) / 2 if h >= 6 else 0.0
        yy, xx = ys[patch > 0].astype(float), xs[patch > 0].astype(float)
        lean = float(np.corrcoef(xx, yy)[0, 1]) if len(xx) > 3 and xx.std() > 0 and yy.std() > 0 else 0.0
        feats = {
            "rel_top": (top - xtop) / xh, "rel_bottom": (bottom - xtop) / xh, "rel_h": h / xh, "rel_w": w / xh,
            "fill": area / max(1, w * h), "pieces": float(len(g)), "rel_area": area / (xh * xh), "lower_piece": lower,
            "mass_y": mass_y, "mass_x": mass_x, "top_half": top_half, "lean": lean, "bulge": bulge,
            "max_piece_lean": max(piece_leans) if piece_leans else lean,
        }
        if len(g) == 1 and feats["rel_bottom"] < -0.1 and feats["rel_h"] < 0.38 and 0.6 <= w / max(1, h) <= 1.7:
            continue  # a round dot well above the letters: an i-dot (italic i's join their neighbours)
        out.append(Group(x0, x1, top, bottom, area, len(g), lower, feats))
    return out, xh


def is_stacked(feats: Dict[str, float]) -> bool:
    """Speck's stress tick over a length dot ('·), by shape: a raised mark that reaches down to the
    length-dot height (well below where an i-dot sits) and is about 0.75+ of the x-height tall.
    Measured on 92 pages: i-dots end ~0.2 x-height ABOVE the letters, length dots ~0.3 INTO them,
    the dot under a stacked tick ~0.4 into them. Readers' labels are unreliable for this mark
    (they wrote 193 of 225 as plain ticks), so this is a rule, not a learned class."""
    return feats["rel_bottom"] > 0.3 and feats["rel_h"] > 0.75 and feats["rel_top"] < -0.2


def classify_shape(f: Dict[str, float]) -> str:
    """Speck raised marks by shape alone (rules measured on 92 pages, Dec 2026):
    stacked tick over dot; length dot (round, solid, at letter-top height); tick (thin, leaning);
    double tick (two leaning pieces side by side); ʾ ")" and ʿ "(" (upright curves, by bulge)."""
    if is_stacked(f):
        return "stack"
    if f["fill"] > 0.68 and f["rel_h"] < 0.42 and f["pieces"] == 1:
        return "dot"
    if f["pieces"] == 2 and f.get("max_piece_lean", f["lean"]) < -0.45:
        return "dtick"  # judged piece by piece: two leaning strokes
    if f["lean"] < -0.45:
        return "tick"
    return "rcomma" if f["bulge"] > 0 else "lcomma"


def strip_ink(pix) -> np.ndarray:
    """Boolean ink mask from a PyMuPDF pixmap (RGB or gray)."""
    a = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    gray = a[..., :3].mean(axis=2) if pix.n >= 3 else a[..., 0]
    return gray < 140


def align_lines(ink: np.ndarray, text: str) -> List[Tuple[Tuple[int, int], str]]:
    """Pair image line bands with transcribed lines. Exact count, or off by one cut-off edge line."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    bands = line_bands(ink)
    if len(bands) == len(lines):
        return list(zip(bands, lines))
    if len(bands) == len(lines) + 1:  # an edge line the reader skipped
        h = ink.shape[0]
        drop_first = bands[0][1] - bands[0][0] < bands[-1][1] - bands[-1][0] or bands[0][0] == 0
        b2 = bands[1:] if drop_first else bands[:-1]
        return list(zip(b2, lines))
    if len(lines) == len(bands) + 1:  # a cut line the image band lost
        if "[cut]" in lines[0]:
            return list(zip(bands, lines[1:]))
        if "[cut]" in lines[-1]:
            return list(zip(bands, lines[:-1]))
    return []


def pair_strip(ink: np.ndarray, text: str) -> List[Dict]:
    """Labelled examples from one strip: only lines whose mark counts match the reading exactly."""
    pairs = align_lines(ink, text)
    rows = []
    for (y0, y1), ln in pairs:
        groups, xh = line_marks(ink[y0:y1])
        want = text_marks(ln)
        if not want or len(groups) != len(want):
            continue
        before = [ln[:m.start()].rstrip()[-1:] for m in MARK_RE.finditer(ln.replace("[cut]", "").replace("[?]", ""))]
        for g, label, prev in zip(groups, want, before):
            rows.append({"label": label, **g.feats, "box": [g.x0, y0 + g.top, g.x1, y0 + g.bottom],
                         "line_text": ln.strip(), "prev_char": prev})
    return rows


class KNN:
    """k-nearest neighbours on standardized features (no sklearn dependency)."""

    def __init__(self, k: int = 7):
        self.k = k

    def fit(self, X: np.ndarray, y: Sequence[str]):
        self.mu, self.sd = X.mean(axis=0), X.std(axis=0) + 1e-6
        self.X, self.y = (X - self.mu) / self.sd, np.array(y)
        return self

    def predict(self, X: np.ndarray) -> List[str]:
        Z = (X - self.mu) / self.sd
        out = []
        for z in Z:
            d = ((self.X - z) ** 2).sum(axis=1)
            nn = self.y[np.argsort(d)[: self.k]]
            vals, counts = np.unique(nn, return_counts=True)
            out.append(str(vals[np.argmax(counts)]))
        return out


def feature_matrix(rows: List[Dict]) -> np.ndarray:
    return np.array([[r[f] for f in FEATURES] for r in rows], dtype=float)
