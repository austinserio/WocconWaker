#!/usr/bin/env python3
"""Prototype: can a tiny local classifier tell Speck's raised marks apart (plain tick vs tick
over dot, etc.)? Free: no API, runs on a laptop or UIC CPU.

Labels come from this session's verified Speck readings (reader_1..8): a line contributes only
when the number of detected mark groups equals the number of marks the reader wrote. The 10
pilot pages are held out of training and used to test. Finally the classifier is run on the
pilot API readings, to see whether it would catch the marks the API readers missed.

  python scripts/mark_detector_proto.py --pdf <Speck pdf>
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

from page_reread.marks import KNN, feature_matrix, line_bands, line_marks, pair_strip, strip_ink, text_marks  # noqa: E402
from page_reread.strips import page_strips  # noqa: E402

SESSION = ROOT / "data/page_reread/speck1934_2026-12-20"
API = ROOT / "data/page_reread/api/speck_pilot_20261220"
PILOT = {13, 15, 66, 67, 68, 69, 71, 72, 73, 75}


def session_texts():
    m = json.loads((SESSION / "manifest.json").read_text())
    texts = {}
    for r in m["readers"]:
        if r["double_read"]:
            continue
        for f in (ROOT / r["folder"] / "out").glob("p*.txt"):
            texts[f.stem] = f.read_text(encoding="utf-8")
    return texts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--dpi", type=int, default=600)
    ap.add_argument("--out", default=str(ROOT / "data/page_reread/marks_proto_20261220.json"))
    a = ap.parse_args()
    doc = fitz.open(a.pdf)
    texts = session_texts()
    pages = sorted({int(k[1:4]) for k in texts})
    rows, inks = [], {}
    lines_total = lines_used = 0
    for p in pages:
        for n, pix in page_strips(doc, p - 1, 6, a.dpi):
            stem = f"p{p:03d}_{n}"
            if stem not in texts:
                continue
            ink = strip_ink(pix)
            if p in PILOT:
                inks[stem] = ink
            got = pair_strip(ink, texts[stem])
            lines_total += sum(1 for ln in texts[stem].splitlines() if text_marks(ln))
            for r in got:
                r["page"] = p
            rows += got
    by_page = collections.Counter(r["page"] for r in rows)
    print(f"labelled mark groups: {len(rows)} from {len(by_page)} pages; label counts:",
          dict(collections.Counter(r["label"] for r in rows)))

    train = [r for r in rows if r["page"] not in PILOT]
    test = [r for r in rows if r["page"] in PILOT]
    clf = KNN(k=7).fit(feature_matrix(train), [r["label"] for r in train])
    pred = clf.predict(feature_matrix(test)) if test else []
    conf = collections.Counter((r["label"], p) for r, p in zip(test, pred))
    acc = sum(r["label"] == p for r, p in zip(test, pred)) / max(1, len(test))
    print(f"held-out pilot pages: {len(test)} marks, accuracy {acc:.1%}")
    labels = sorted({r["label"] for r in rows})
    print("confusion (row = reading's label, col = predicted):")
    print("        " + " ".join(f"{l:>7}" for l in labels))
    for t in labels:
        print(f"{t:>7} " + " ".join(f"{conf[(t, p)]:>7}" for p in labels))
    stack_t = [p for r, p in zip(test, pred) if r["label"] == "stack"]
    tick_t = [p for r, p in zip(test, pred) if r["label"] == "tick"]
    print(f"stack recall {sum(p == 'stack' for p in stack_t)}/{len(stack_t)}; "
          f"plain ticks called stack {sum(p == 'stack' for p in tick_t)}/{len(tick_t)}")

    # Would it catch what the API readers missed? Align the API reader's marks per line by order,
    # and flag groups where the classifier disagrees with the API reading.
    flags = []
    full = KNN(k=7).fit(feature_matrix(rows), [r["label"] for r in rows])
    for stem, ink in sorted(inks.items()):
        f = API / "reader_1" / "out" / f"{stem}.txt"
        if not f.exists():
            continue
        lines = [ln for ln in f.read_text(encoding="utf-8").splitlines() if ln.strip()]
        bands = line_bands(ink)
        if len(bands) != len(lines):
            continue
        for (y0, y1), ln in zip(bands, lines):
            groups, _ = line_marks(ink[y0:y1])
            want = text_marks(ln)
            if not want or len(groups) != len(want):
                continue
            preds = full.predict(feature_matrix([g.feats for g in groups]))
            for g, w, pr in zip(groups, want, preds):
                if w != pr:
                    flags.append({"strip": stem, "line": ln.strip()[:70], "api": w, "detector": pr})
    print(f"\nAPI pilot reads where the detector disagrees on a mark: {len(flags)}")
    for fl in flags:
        if fl["strip"].startswith(("p066", "p069")):
            print("  ", fl)
    Path(a.out).write_text(json.dumps({"rows": len(rows), "held_out_accuracy": acc,
                                       "confusion": {f"{k[0]}->{k[1]}": v for k, v in conf.items()},
                                       "flags": flags}, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
