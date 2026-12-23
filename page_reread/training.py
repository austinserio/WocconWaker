"""Training pairs for a local page reader, from double-read runs.

A strip becomes a training pair only when two independent readers wrote the same text for it
(after the sheet's look-alike folds). Strips where they differ go to ``disputed.jsonl`` for a
person to settle; settled strips are the most valuable examples, because they are where models
struggle. Runs marked ``split: validation`` or ``test`` in their manifest, and every source on
``LOCKED_SHEETS``, are never exported as training data: they are how a local model is graded on
material it has never seen (Woccon sources validate a model trained on Catawba ones).

See docs/LOCAL_READER_PLAN.md.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Dict, List

from .notation import Sheet

# Held out from training for good: Woccon sources are the validation set for Catawba-trained models.
LOCKED_SHEETS = frozenset({"rudes2000"})


def _lines(sheet: Sheet, text: str) -> List[str]:
    return [" ".join(sheet.clean(ln).split()) for ln in text.splitlines() if ln.strip()]


def compare_strips(run_dir: Path, sheet: Sheet, a: int = 1, b: int = 2) -> List[Dict]:
    """Per-strip agreement between reader ``a`` and reader ``b``."""
    run_dir = Path(run_dir)
    m = json.loads((run_dir / "manifest.json").read_text())
    folders = {r["reader"]: Path(r["folder"]) for r in m["readers"]}
    rows = []
    for fa in sorted((folders[a] / "out").glob("p*.txt")):
        fb = folders[b] / "out" / fa.name
        if not fb.exists():
            continue
        la, lb = _lines(sheet, fa.read_text(encoding="utf-8")), _lines(sheet, fb.read_text(encoding="utf-8"))
        same_lines = sum(x == y for x, y in zip(la, lb))
        rows.append({
            "strip": fa.stem, "page": int(fa.stem[1:4]), "n": int(fa.stem.split("_")[1]),
            "agreed": la == lb, "lines_a": len(la), "lines_b": len(lb), "same_lines": same_lines,
            "image": str(folders[a] / "strips" / f"{fa.stem}.png"),
            "text_a": fa.read_text(encoding="utf-8").rstrip("\n"), "text_b": fb.read_text(encoding="utf-8").rstrip("\n"),
        })
    return rows


def export_pairs(run_dir: Path, sheet: Sheet, out_dir: Path) -> Dict:
    """Write agreed strips to ``out_dir/<source>/pairs.jsonl`` (+ images) and disputes alongside."""
    run_dir = Path(run_dir)
    m = json.loads((run_dir / "manifest.json").read_text())
    split = m.get("split", "train")
    if sheet.id in LOCKED_SHEETS or split != "train":
        raise PermissionError(f"{sheet.id} ({split}) is held out for validation; it is never training data")
    rows = compare_strips(run_dir, sheet)
    dest = Path(out_dir) / sheet.id
    (dest / "images").mkdir(parents=True, exist_ok=True)
    run_name = run_dir.name
    agreed = disputed = 0
    with (dest / "pairs.jsonl").open("a", encoding="utf-8") as fp, \
            (dest / "disputed.jsonl").open("a", encoding="utf-8") as fd:
        for r in rows:
            base = {"source": sheet.id, "run": run_name, "page": r["page"], "strip": r["n"],
                    "pdf": m["pdf"], "dpi": m["dpi"], "strips_per_page": m["strips_per_page"]}
            if r["agreed"]:
                img = dest / "images" / f"{run_name}_{r['strip']}.png"
                if not img.exists():
                    shutil.copyfile(r["image"], img)
                fp.write(json.dumps({**base, "image": str(img.relative_to(dest)), "text": r["text_a"],
                                     "label": "double_read_agreed"}, ensure_ascii=False) + "\n")
                agreed += 1
            else:
                fd.write(json.dumps({**base, "image": r["image"], "text_a": r["text_a"], "text_b": r["text_b"],
                                     "same_lines": r["same_lines"], "lines": max(r["lines_a"], r["lines_b"])},
                                    ensure_ascii=False) + "\n")
                disputed += 1
    return {"source": sheet.id, "agreed": agreed, "disputed": disputed, "out": str(dest)}
