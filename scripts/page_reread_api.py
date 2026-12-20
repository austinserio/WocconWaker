#!/usr/bin/env python3
"""Run page readers through the Anthropic API (unattended, on UIC), grade them, export training pairs.

  # read pages 13,15,66-69 of Speck twice each, stop at $5
  python scripts/page_reread_api.py run --pdf <pdf> --sheet speck1934 --pages 13,15,66-69 \\
      --run-dir data/page_reread/api/speck_pilot --budget 5 --key-file /run/secrets/anthropic-reader.env

  python scripts/page_reread_api.py cost  --run-dir <run>
  python scripts/page_reread_api.py grade --run-dir <run> --sheet speck1934 [--key <answer key>] [--compare <session run>]
  python scripts/page_reread_api.py export --run-dir <run> --sheet speck1934 --out data/training/strips

Every strip is read by two independent calls. See page_reread/api_reader.py and
docs/LOCAL_READER_PLAN.md. The API key comes only from --key-file.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from page_reread.api_reader import prepare_api_run, read_key_file, run_api_readers, run_cost_summary  # noqa: E402
from page_reread.grade import grade_double_read, grade_key, load_key  # noqa: E402
from page_reread.notation import load_sheet  # noqa: E402
from page_reread.readings import load_readings  # noqa: E402
from page_reread.training import compare_strips, export_pairs  # noqa: E402


def parse_pages(spec: str):
    pages = set()
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-")
            pages.update(range(int(a), int(b) + 1))
        elif part:
            pages.add(int(part))
    return sorted(pages)


def cmd_run(a):
    sheet = load_sheet(a.sheet)
    prepare_api_run(Path(a.pdf), Path(a.run_dir), sheet, parse_pages(a.pages), readers=2,
                    model=a.model, effort=a.effort, split=a.split, dpi=a.dpi)
    res = run_api_readers(Path(a.run_dir), key=read_key_file(Path(a.key_file)), budget_usd=a.budget,
                          workers=a.workers)
    print(json.dumps(res, indent=2))
    print(json.dumps(run_cost_summary(Path(a.run_dir)), indent=2))


def cmd_cost(a):
    print(json.dumps(run_cost_summary(Path(a.run_dir)), indent=2))


def cmd_grade(a):
    sheet = load_sheet(a.sheet)
    run = Path(a.run_dir)
    pages = set(json.loads((run / "manifest.json").read_text())["pages"])
    r1 = load_readings(run, sheet, readers=[1])
    r2 = load_readings(run, sheet, readers=[2])
    out = {"double_read_marked_words": grade_double_read(r1, r2)}
    strips = compare_strips(run, sheet)
    out["strips_identical"] = f"{sum(s['agreed'] for s in strips)}/{len(strips)}"
    out["lines_identical"] = f"{sum(s['same_lines'] for s in strips)}/{sum(max(s['lines_a'], s['lines_b']) for s in strips)}"
    if a.key:
        key = [k for k in load_key(Path(a.key)) if k["page"] in pages]
        for name, rd in (("reader_1", r1), ("reader_2", r2)):
            g = grade_key(rd, key)
            out[f"answer_key_{name}"] = {k: g[k] for k in ("n", "exact_markclass", "exact_strict", "letters")} | {
                "misses": g["misses"]}
    if a.compare:
        session = load_readings(Path(a.compare), sheet)
        session.text = {p: t for p, t in session.text.items() if p in pages}
        out["vs_session_readers_marked_words"] = grade_double_read(session, r1)
    print(json.dumps(out, indent=2, ensure_ascii=False))


def cmd_export(a):
    print(json.dumps(export_pairs(Path(a.run_dir), load_sheet(a.sheet), Path(a.out)), indent=2))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--pdf", required=True)
    r.add_argument("--sheet", required=True)
    r.add_argument("--pages", required=True, help="e.g. 13,15,66-69")
    r.add_argument("--run-dir", required=True)
    r.add_argument("--budget", type=float, required=True, help="hard cap in USD for this run")
    r.add_argument("--key-file", required=True)
    r.add_argument("--model", default="claude-opus-5-5")
    r.add_argument("--effort", default="medium", choices=["low", "medium", "high", "xhigh", "max"])
    r.add_argument("--split", default="train", choices=["train", "validation", "test"])
    r.add_argument("--workers", type=int, default=4)
    r.add_argument("--dpi", type=int, default=300)
    r.set_defaults(fn=cmd_run)
    c = sub.add_parser("cost")
    c.add_argument("--run-dir", required=True)
    c.set_defaults(fn=cmd_cost)
    g = sub.add_parser("grade")
    g.add_argument("--run-dir", required=True)
    g.add_argument("--sheet", required=True)
    g.add_argument("--key")
    g.add_argument("--compare", help="a session run dir with readings of the same pages")
    g.set_defaults(fn=cmd_grade)
    e = sub.add_parser("export")
    e.add_argument("--run-dir", required=True)
    e.add_argument("--sheet", required=True)
    e.add_argument("--out", required=True)
    e.set_defaults(fn=cmd_export)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
