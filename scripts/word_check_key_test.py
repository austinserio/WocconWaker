#!/usr/bin/env python3
"""Smallest test of the zoomed word check: read only the answer-key words, cropped and enlarged.

Answers one question: does a single-word crop recover marks that strip reads missed?
Cost: (key entries x candidates) small reads, a few cents. Run on UIC with the reader key file.

  python scripts/word_check_key_test.py --pdf <pdf> --sheet speck1934 --key <key.json> \\
      --pages 13,15,66-69,71-73,75 --out <dir> --key-file /run/secrets/anthropic-reader.env --budget 0.30
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import fitz  # noqa: E402

from page_reread.api_reader import Budget, _one_call, call_cost, read_key_file  # noqa: E402
from page_reread.grade import load_key  # noqa: E402
from page_reread.notation import load_sheet  # noqa: E402
from page_reread.prompt import build_reader_prompt  # noqa: E402
from page_reread.word_check import WORD_NOTE, best_reading, candidate_boxes, crop_word  # noqa: E402
from scripts.page_reread_api import parse_pages  # noqa: E402


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--pdf", required=True)
    p.add_argument("--sheet", required=True)
    p.add_argument("--key", required=True)
    p.add_argument("--pages", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--key-file", required=True)
    p.add_argument("--budget", type=float, required=True)
    p.add_argument("--candidates", type=int, default=3)
    p.add_argument("--effort", default="medium")
    a = p.parse_args()

    import anthropic

    sheet = load_sheet(a.sheet)
    prompt = build_reader_prompt(sheet) + WORD_NOTE
    pages = set(parse_pages(a.pages))
    key = [k for k in load_key(Path(a.key)) if k["page"] in pages]
    doc = fitz.open(a.pdf)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    client = anthropic.Anthropic(api_key=read_key_file(Path(a.key_file)), max_retries=4)
    budget = Budget(cap_usd=a.budget, est_per_call=0.01)
    results = []
    for i, k in enumerate(key):
        page = doc[k["page"] - 1]
        reads = []
        for j, (ratio, bbox, tl_word) in enumerate(candidate_boxes(page, sheet, k["printed"], a.candidates)):
            if not budget.reserve():
                break
            img = out / f"k{i:02d}_p{k['page']:03d}_c{j}.png"
            crop_word(page, bbox).save(str(img))
            resp = _one_call(client, "claude-opus-5-5", a.effort, prompt, img, 8000)
            cost = call_cost("claude-opus-5-5", resp.usage)
            budget.settle(cost)
            text = "".join(b.text for b in resp.content if b.type == "text").strip()
            reads.append(text)
        best = best_reading(sheet, k["printed"], reads)
        results.append({"page": k["page"], "printed": k["printed"], **best, "crops": reads})
    n_ok = sum(r["exact_markclass"] for r in results)
    summary = {"key_words": len(results), "exact_markclass": n_ok, "spent_usd": round(budget.spent, 4),
               "results": results}
    (out / "result.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "results"}))
    for r in results:
        print(("OK  " if r["exact_markclass"] else "MISS"), r["page"], r["printed"], "->", r["reading"])


if __name__ == "__main__":
    main()
