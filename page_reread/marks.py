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
MARK_RE = re.compile(r"·'|'·|''|'ʾ|'ʼ|'|ʾ|ʼ|ʿ|·")
MARK_CLASS = {"·'": "stack", "'·": "stack", "''": "dtick", "'ʾ": "tick_rcomma", "'ʼ": "tick_rcomma", "'": "tick",
              "ʾ": "rcomma", "ʼ": "rcomma", "ʿ": "lcomma", "·": "dot"}
_ENGLISH = set("the a an of to and i is not he she it my we you they his her was be do did have has had in on at "
               "for with that this what when then there go come came went said say man men woman one two".split())


def is_english_line(line: str) -> bool:
    """A gloss / translation line: plain ASCII, and any apostrophes are English contractions
    (Speck's Catawba lines almost always carry ticks or non-ASCII letters)."""
    if any(ord(c) > 127 for c in line):
        return False
    rest = re.sub(r"(?i)\b[a-z]+n't\b|\b[a-z]+'(s|ll|re|ve|d|m)\b|\bo'clock\b", "", line)
    return "'" not in rest and bool(re.search(r"[A-Za-z]{2,}", line))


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
        pieces_desc = piece_shapes(ink_line, g, xtop, xh)
        piece_leans = [pd["lean"] for pd in pieces_desc]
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
        feats["piece_kinds"] = "+".join(piece_kind(pd) for pd in pieces_desc)
        feats["pieces_desc"] = pieces_desc
        out.append(Group(x0, x1, top, bottom, area, len(g), lower, feats))
    return out, xh


def piece_shapes(ink_line: np.ndarray, comps: List[Tuple], xtop: float, xh: float) -> List[Dict[str, float]]:
    """Shape of each piece of a mark group, measured on that piece's own pixels, left to right."""
    from scipy import ndimage

    gx0, gx1 = min(c[0] for c in comps), max(c[1] for c in comps)
    gy0, gy1 = min(c[2] for c in comps), max(c[3] for c in comps)
    lab, _ = ndimage.label(ink_line[gy0:gy1, gx0:gx1], structure=np.ones((3, 3), dtype=int))
    out = []
    for k, sl in enumerate(ndimage.find_objects(lab), 1):
        if sl is None:
            continue
        q = (lab[sl] == k).astype(float)
        if q.sum() < 6:
            continue
        h, w = q.shape
        ys, xs = np.mgrid[0:h, 0:w]
        qy, qx = ys[q > 0].astype(float), xs[q > 0].astype(float)
        lean = float(np.corrcoef(qx, qy)[0, 1]) if qx.std() > 0 and qy.std() > 0 else 0.0
        t3 = max(1, h // 3)

        def cx(r):
            m = q[r].sum()
            return float((q[r] * xs[r]).sum() / m / max(1, w - 1)) if m else 0.5
        bulge = cx(slice(t3, h - t3)) - (cx(slice(0, t3)) + cx(slice(h - t3, h))) / 2 if h >= 6 else 0.0
        top = gy0 + sl[0].start
        out.append({"x": gx0 + sl[1].start, "lean": lean, "bulge": bulge, "fill": float(q.sum() / (h * w)),
                    "rel_area": float(q.sum()) / (xh * xh), "thick": float(q.sum()) / max(1, h) / xh,
                    "aspect": h / max(1, w), "rel_h": h / xh, "rel_top": (top - xtop) / xh,
                    "rel_bottom": (top + h - xtop) / xh})
    return sorted(out, key=lambda d: d["x"])


def piece_kind(p: Dict[str, float]) -> str:
    """tick (thin, leaning), dot (small, round, solid), ʾ ")" / ʿ "(" (upright curves), or other."""
    if p["rel_h"] < 0.45 and 0.55 <= p["aspect"] <= 1.8 and p["fill"] > 0.55:
        return "dot"
    if p["lean"] < -0.4 and p["aspect"] > 1.2:
        return "tick"
    if abs(p["lean"]) < 0.4 and p["aspect"] > 1.1:
        if p["bulge"] > 0.08:
            return "rcomma"
        if p["bulge"] < -0.08:
            return "lcomma"
    return "other"


def is_stacked(feats: Dict[str, float]) -> bool:
    """Speck's stress tick over a length dot ('·), by shape: a raised mark that reaches down to the
    length-dot height (well below where an i-dot sits) and is about 0.75+ of the x-height tall.
    Measured on 92 pages: i-dots end ~0.2 x-height ABOVE the letters, length dots ~0.3 INTO them,
    the dot under a stacked tick ~0.4 into them. Readers' labels are unreliable for this mark
    (they wrote 193 of 225 as plain ticks), so this is a rule, not a learned class."""
    return feats["rel_bottom"] > 0.3 and feats["rel_h"] > 0.75 and feats["rel_top"] < -0.2


def classify_shape(f: Dict) -> str:
    """Speck raised mark by shape alone, from its pieces (Dec 2026 rules, checked by eye):
    stack = stress on a long vowel (tick over a dot, merged "!" or dot and tick side by side);
    dtick = two leaning ticks; tick; dot; rcomma ʾ ")"; lcomma ʿ "("; tick_rcomma = tick then ʾ;
    unknown = anything else (never forced into a class)."""
    kinds = [k for k in str(f.get("piece_kinds", "")).split("+") if k]
    if is_stacked(f) and "dot" in kinds:
        return "stack"
    if is_stacked(f) and len(kinds) == 1:
        # a merged "!" slants like a tick; an upright tall mark is a footnote figure, "?" or "!"
        return "stack" if f.get("lean", 0.0) < -0.3 else "unknown"
    if len(kinds) == 1:
        return kinds[0] if kinds[0] != "other" else "unknown"
    if len(kinds) == 2:
        a, b = kinds
        if a == b == "tick":
            return "dtick"
        if {a, b} == {"tick", "dot"}:
            return "stack"
        if (a, b) == ("tick", "rcomma"):
            return "tick_rcomma"
    if "tick" in kinds and "dot" in kinds:
        return "stack"
    return "unknown"


def count_hooked_vowels(line: str) -> int:
    """Letters carrying a nasal hook (ogonek, U+0328) on a transcribed line."""
    import unicodedata

    t = unicodedata.normalize("NFD", line)
    # readers sometimes write the hook as a combining cedilla (U+0327), which looks the same
    return t.count("\u0328") + len(re.findall("[aeiouəɔ]\u0327", t, flags=re.I))


def line_hooks(ink_line: np.ndarray) -> List[Dict[str, float]]:
    """Shallow dips below the baseline that hang from a letter: nasal hooks (ogonek).

    For every component that reaches up into the letters, the ink below the baseline is split
    into separate dips; a dip 0.15-0.55 x-height deep and narrow is a hook, a deeper one is a
    descender (p, y, g, q, j). Commas and full stops are separate blobs that do not reach up into
    the letters, so they are skipped.
    """
    from scipy import ndimage

    comps = [c for c in _components(ink_line) if c[4] >= 4]
    if len(comps) < 3:
        return []
    areas = np.array([c[4] for c in comps])
    big = [c for c in comps if c[4] >= np.percentile(areas, 45)]
    baseline = float(np.median([c[3] for c in big]))
    hs = np.array([c[3] - c[2] for c in big])
    body = [c for c in big if abs(c[3] - baseline) <= 0.2 * np.median(hs) and (c[3] - c[2]) <= np.percentile(hs, 60)]
    if not body:
        return []
    xtop = float(np.median([c[2] for c in body]))
    xh = max(4.0, baseline - xtop)
    cut = int(round(baseline + 0.08 * xh))
    out = []
    lab_all, _ = ndimage.label(ink_line, structure=np.ones((3, 3), dtype=int))
    for x0, x1, t, b, a in comps:
        if b <= cut or t > xtop + 0.5 * xh:
            continue  # nothing below the line, or a blob that doesn't reach up into the letters
        below = ink_line[cut:b, x0:x1].copy()
        # keep only this component's pixels
        ids = lab_all[t:b, x0:x1]
        cid = np.bincount(ids[ids > 0]).argmax() if (ids > 0).any() else 0
        below &= (lab_all[cut:b, x0:x1] == cid)
        sub, n = ndimage.label(below, structure=np.ones((3, 3), dtype=int))
        for k, sl in enumerate(ndimage.find_objects(sub), 1):
            if sl is None:
                continue
            q = sub[sl] == k
            if q.sum() < 6:
                continue
            depth = (cut + sl[0].stop - baseline) / xh
            width = (sl[1].stop - sl[1].start) / xh
            hh, ww = q.shape
            ys, xs = np.mgrid[0:hh, 0:ww]
            qy, qx = ys[q].astype(float), xs[q].astype(float)
            lean = float(np.corrcoef(qx, qy)[0, 1]) if qx.std() > 0 and qy.std() > 0 else 0.0
            t3 = max(1, hh // 3)
            top_x = float(qx[qy < t3].mean()) if (qy < t3).any() else ww / 2
            bot_x = float(qx[qy >= hh - t3].mean()) if (qy >= hh - t3).any() else ww / 2
            # where the dip hangs from: its left edge relative to the component it belongs to
            rel_pos = (sl[1].start) / max(1, x1 - x0)
            shape = {"lean": lean, "fill": float(q.sum() / (hh * ww)), "curl": (bot_x - top_x) / xh,
                     "rel_pos": rel_pos, "rel_area": float(q.sum()) / (xh * xh)}
            out.append({"x": x0 + sl[1].start, "depth": depth, "width": width, **shape,
                        "kind": "hook" if 0.15 <= depth <= 0.55 and width <= 0.6 else
                                ("descender" if depth > 0.55 else "other")})
    return sorted(out, key=lambda d: d["x"])


def strip_ink(pix) -> np.ndarray:
    """Boolean ink mask from a PyMuPDF pixmap (RGB or gray)."""
    a = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    gray = a[..., :3].mean(axis=2) if pix.n >= 3 else a[..., 0]
    return gray < 140


def align_line_indices(ink: np.ndarray, text: str) -> List[Tuple[Tuple[int, int], int]]:
    """Like align_lines, but returns the index of each paired line in ``text.splitlines()``."""
    raw = text.splitlines()
    idx = [i for i, ln in enumerate(raw) if ln.strip()]
    pairs = align_lines(ink, text)
    out, j = [], 0
    for band, ln in pairs:
        while j < len(idx) and raw[idx[j]] != ln:
            j += 1
        if j < len(idx):
            out.append((band, idx[j]))
            j += 1
    return out


def align_lines(ink: np.ndarray, text: str) -> List[Tuple[Tuple[int, int], str]]:
    """Pair image line bands with transcribed lines.

    Tries dropping up to one band and/or one line at either edge (strips cut lines at the top and
    bottom) and keeps the pairing where the most lines agree: a Catawba line's raised-mark count
    equals the reading's, and an English line has no raised marks.
    """
    lines = [ln for ln in text.splitlines() if ln.strip()]
    bands = line_bands(ink)
    if not lines or not bands:
        return []
    marks_per_band = [len(line_marks(ink[a:b])[0]) for a, b in bands]

    def score(bidx, lidx):
        sc = 0
        for bi, li in zip(bidx, lidx):
            ln = lines[li]
            if is_english_line(ln):
                sc += 1 if marks_per_band[bi] <= 1 else 0
            else:
                want = len(text_marks(ln))
                sc += 2 if want and marks_per_band[bi] == want else (1 if abs(marks_per_band[bi] - want) <= 1 else 0)
        return sc

    best, best_sc = None, -1
    for bs in (0, 1):
        for be in (0, 1):
            for ls in (0, 1):
                for le in (0, 1):
                    bidx = list(range(bs, len(bands) - be))
                    lidx = list(range(ls, len(lines) - le))
                    if not bidx or len(bidx) != len(lidx):
                        continue
                    sc = score(bidx, lidx) - 0.5 * (bs + be + ls + le)  # prefer dropping nothing
                    if sc > best_sc:
                        best, best_sc = (bidx, lidx), sc
    if best is None:
        return []
    return [(bands[bi], lines[li]) for bi, li in zip(*best)]


def pair_strip(ink: np.ndarray, text: str) -> List[Dict]:
    """Labelled examples from one strip: only lines whose mark counts match the reading exactly."""
    pairs = align_lines(ink, text)
    rows = []
    for (y0, y1), ln in pairs:
        if is_english_line(ln):
            continue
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
