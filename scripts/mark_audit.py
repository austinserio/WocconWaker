#!/usr/bin/env python3
"""Audit readers' raised marks against the printed shapes (Speck 1934), with review sheets.

For every line where the detector's mark groups pair one-to-one with the marks a reader wrote,
compares the reader's mark with the shape class (page_reread.marks.classify_shape). Prints a
shape-vs-reader table and writes one PNG sheet per disagreement type, so a person can check
whether the reader or the rule is wrong. Free: no API.

  python scripts/mark_audit.py --pdf <Speck pdf> --readings session --out data/review/mark_audit
  python scripts/mark_audit.py --pdf <pdf> --readings data/page_reread/api/speck_pilot_20261220 --pages 13,15,66-69,71-73,75
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import fitz  # noqa: E402
import numpy as np  # noqa: E402

from page_reread.marks import align_lines, classify_shape, is_english_line, line_marks, strip_ink, text_marks  # noqa: E402
from page_reread.strips import page_strips  # noqa: E402

SESSION = ROOT / "data/page_reread/speck1934_2026-12-20"
CLASSES = ("tick", "dtick", "dot", "stack", "rcomma", "lcomma", "tick_rcomma", "unknown")


def parse_pages(spec):
    out = set()
    for part in spec.split(","):
        if "-" in part:
            a, b = part.split("-")
            out.update(range(int(a), int(b) + 1))
        elif part.strip():
            out.add(int(part))
    return sorted(out)


def load_texts(spec: str):
    run = SESSION if spec == "session" else Path(spec)
    m = json.loads((run / "manifest.json").read_text())
    texts = {}
    readers = [r for r in m["readers"] if not r["double_read"]] or m["readers"][:1]
    for r in readers:
        folder = Path(r["folder"])
        folder = folder if folder.is_absolute() else ROOT / folder
        for f in (folder / "out").glob("p*.txt"):
            texts.setdefault(f.stem, f.read_text(encoding="utf-8"))
    return texts


def sheet(tiles, path, cols=7):
    import PIL.Image as I
    import PIL.ImageDraw as D

    if not tiles:
        return
    tw = max(t.width for _, t in tiles)
    th = max(t.height for _, t in tiles) + 22
    rows = (len(tiles) + cols - 1) // cols
    out = I.new("RGB", (cols * (tw + 10) + 10, rows * th + 10), "white")
    dr = D.Draw(out)
    for i, (label, t) in enumerate(tiles):
        x, y = 10 + (i % cols) * (tw + 10), 10 + (i // cols) * th
        out.paste(t, (x, y + 18))
        dr.text((x, y + 2), f"{i + 1}. {label}", fill=(0, 0, 0))
    out.save(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--readings", default="session")
    ap.add_argument("--pages", default="1-92")
    ap.add_argument("--out", default=str(ROOT / "data/review/mark_audit"))
    ap.add_argument("--per-sheet", type=int, default=14)
    a = ap.parse_args()
    import PIL.Image as I
    import PIL.ImageDraw as D

    doc = fitz.open(a.pdf)
    texts = load_texts(a.readings)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    conf = collections.Counter()
    samples = collections.defaultdict(list)
    lines_seen = lines_paired = 0
    for p in parse_pages(a.pages):
        for n, pix in page_strips(doc, p - 1, 6, 600):
            stem = f"p{p:03d}_{n}"
            t = texts.get(stem)
            if not t:
                continue
            ink = strip_ink(pix)
            gray = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[..., 0]
            for (y0, y1), ln in align_lines(ink, t):
                if is_english_line(ln):
                    continue
                want = text_marks(ln)
                if not want:
                    continue
                lines_seen += 1
                groups, _ = line_marks(ink[y0:y1])
                if len(groups) != len(want):
                    continue
                lines_paired += 1
                for g, label in zip(groups, want):
                    shape = classify_shape(g.feats)
                    conf[(shape, label)] += 1
                    key = f"shape_{shape}__reader_{label}"
                    if shape != label and len(samples[key]) < a.per_sheet:
                        X0, X1 = max(0, g.x0 - 90), min(gray.shape[1], g.x1 + 60)
                        Y0, Y1 = max(0, y0 + g.top - 20), min(gray.shape[0], y0 + g.bottom + 50)
                        im = I.fromarray(gray[Y0:Y1, X0:X1]).convert("RGB")
                        im = im.resize((im.width * 2, im.height * 2))
                        D.Draw(im).rectangle([(g.x0 - X0 - 3) * 2, (y0 + g.top - Y0 - 3) * 2,
                                              (g.x1 - X0 + 3) * 2, (y0 + g.bottom - Y0 + 3) * 2],
                                             outline=(220, 30, 30), width=3)
                        samples[key].append((stem, im))
    print(f"Catawba lines with marks: {lines_seen}; paired one-to-one: {lines_paired} ({lines_paired / max(1, lines_seen):.0%})")
    print(f"{'shape':12} {'n':>5}  agree   reader wrote instead")
    for sh in CLASSES:
        row = {lab: v for (s_, lab), v in conf.items() if s_ == sh}
        tot = sum(row.values())
        if tot:
            print(f"{sh:12} {tot:5}  {row.get(sh, 0) / tot:5.0%}   { {k: v for k, v in row.items() if k != sh} }")
    for key, tiles in samples.items():
        sheet(tiles, out / f"{key}.png")
    (out / "confusion.json").write_text(json.dumps({f"{k[0]}->{k[1]}": v for k, v in conf.items()}, indent=2))
    print(f"review sheets: {out}")


if __name__ == "__main__":
    main()
