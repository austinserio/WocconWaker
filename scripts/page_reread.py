#!/usr/bin/env python3
"""Verified page re-reading of a scanned source (see docs/PAGE_REREAD.md).

    # 1. cut strips into isolated reader folders (+ a double-read folder)
    python scripts/page_reread.py prepare --pdf "<source>.pdf" --sheet speck1934 \
        --run data/page_reread/speck1934 --double-read 10,11,12,13,55,56,57,58

    # 2. run one clean-context page-reader agent per folder (Claude Code: the page-reader agent,
    #    model opus, with the folder's TASK.txt as its instructions), then check progress:
    python scripts/page_reread.py status --run data/page_reread/speck1934

    # 3. calibration gate (answer key = page-checked forms; see grade.load_key for the format)
    python scripts/page_reread.py grade --run data/page_reread/speck1934 --sheet speck1934 --key key.json

    # 4. match stored entries to the readings (writes matches.json; changes nothing)
    python scripts/page_reread.py match --run ... --sheet speck1934 --staging "woccon_language/catawba_staging/<file>.json"

    # 5. apply (backs up staging; updates the panel DB when DATABASE_URL is set). Refuses unless
    #    the run passed calibration, unless --force.
    python scripts/page_reread.py apply --run ... --staging ... --method opus_page_reread_2026-12-20
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from page_reread.apply import apply_matches, check_staging_panel_agree  # noqa: E402
from page_reread.grade import calibrate  # noqa: E402
from page_reread.match import match_entries, summarize  # noqa: E402
from page_reread.notation import available_sheets, load_sheet  # noqa: E402
from page_reread.prompt import build_reader_prompt  # noqa: E402
from page_reread.readings import load_readings  # noqa: E402
from page_reread.strips import prepare_run, run_status  # noqa: E402


def _pages(s: str | None):
    if not s:
        return None
    out = []
    for part in s.split(","):
        if "-" in part:
            a, b = part.split("-")
            out += range(int(a), int(b) + 1)
        elif part.strip():
            out.append(int(part))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("sheets", help="list notation sheets")
    p = sub.add_parser("prompt", help="print the reader prompt for a sheet")
    p.add_argument("--sheet", default="default")

    p = sub.add_parser("prepare", help="cut strips into reader folders")
    p.add_argument("--pdf", required=True, type=Path)
    p.add_argument("--sheet", default="default")
    p.add_argument("--run", required=True, type=Path)
    p.add_argument("--pages", help="e.g. 1-40,52 (default: all)")
    p.add_argument("--pages-per-reader", type=int, default=12)
    p.add_argument("--strips-per-page", type=int, default=6)
    p.add_argument("--dpi", type=int, default=300)
    p.add_argument("--double-read", help="pages for an independent second reader, e.g. 10-13,55-58")
    p.add_argument("--overwrite", action="store_true")

    p = sub.add_parser("status", help="reader progress")
    p.add_argument("--run", required=True, type=Path)

    p = sub.add_parser("grade", help="calibration gate")
    p.add_argument("--run", required=True, type=Path)
    p.add_argument("--sheet", default="default")
    p.add_argument("--key", type=Path, help="answer key JSON")

    p = sub.add_parser("match", help="match staging entries to readings -> <run>/matches.json")
    p.add_argument("--run", required=True, type=Path)
    p.add_argument("--sheet", default="default")
    p.add_argument("--staging", required=True, type=Path)

    p = sub.add_parser("apply", help="apply <run>/matches.json to staging (+ panel DB)")
    p.add_argument("--run", required=True, type=Path)
    p.add_argument("--staging", required=True, type=Path)
    p.add_argument("--method", required=True, help="label stored in each entry's verification record")
    p.add_argument("--no-db", action="store_true", help="staging file only")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--force", action="store_true", help="apply even if calibration did not pass")

    a = ap.parse_args()
    if a.cmd == "sheets":
        print("\n".join(available_sheets()))
    elif a.cmd == "prompt":
        print(build_reader_prompt(load_sheet(a.sheet)))
    elif a.cmd == "prepare":
        m = prepare_run(a.pdf, a.run, load_sheet(a.sheet), pages=_pages(a.pages), pages_per_reader=a.pages_per_reader,
                        strips_per_page=a.strips_per_page, dpi=a.dpi, double_read_pages=_pages(a.double_read) or (),
                        overwrite=a.overwrite)
        for r in m["readers"]:
            print(f"reader_{r['reader']}: pages {r['pages'][0]}-{r['pages'][-1]}{'  (double read)' if r['double_read'] else ''}  -> {r['folder']}/TASK.txt")
    elif a.cmd == "status":
        for r in run_status(a.run):
            print(f"reader_{r['reader']:<2} pages {r['pages']:<8} {r['done']:>4}/{r['total']}{'  double read' if r['double_read'] else ''}")
    elif a.cmd == "grade":
        res = calibrate(a.run, load_sheet(a.sheet), a.key)
        (a.run / "calibration.json").write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
        k, d = res.get("key"), res.get("double_read")
        if k:
            print(f"answer key: {k['exact_markclass']}/{k['n']} exact (raised marks as one class), "
                  f"{k['exact_strict']}/{k['n']} strict, {k['letters']}/{k['n']} letters")
            for miss in k["misses"]:
                print(f"   p{miss['page']} {miss['printed']!r} -> {miss['reader']!r} ({miss['why']})")
        if d:
            print(f"double read: {d['agree']}/{d['total']} marked words identical ({d['rate']:.0%})" if d["rate"] is not None else "double read: no overlap")
        print("PASSED" if res["passed"] else "NOT PASSED: " + "; ".join(res["reasons"]))
        return 0 if res["passed"] else 2
    elif a.cmd == "match":
        sheet = load_sheet(a.sheet)
        entries = json.loads(a.staging.read_text(encoding="utf-8"))["catawba_entries"]
        matches = match_entries(load_readings(a.run, sheet), entries)
        (a.run / "matches.json").write_text(json.dumps({"staging": str(a.staging), "sheet": sheet.id, "matches": matches},
                                                       indent=1, ensure_ascii=False), encoding="utf-8")
        for k, v in sorted(summarize(matches).items(), key=lambda kv: -kv[1]):
            print(f"{v:6}  {k}")
    elif a.cmd == "apply":
        cal = a.run / "calibration.json"
        if not a.force and (not cal.is_file() or not json.loads(cal.read_text()).get("passed")):
            print("Refusing: run `grade` first and pass calibration (or use --force).", file=sys.stderr)
            return 2
        mj = json.loads((a.run / "matches.json").read_text(encoding="utf-8"))
        session = None
        if not a.no_db:
            from dotenv import load_dotenv
            load_dotenv(ROOT / ".env")
            from panel_api.db import get_session_factory
            session = get_session_factory()()
        res = apply_matches(a.staging, mj["matches"], a.method, session=session,
                            backup_dir=ROOT / "data/backups", dry_run=a.dry_run)
        print(json.dumps(res, indent=2))
        if session is not None and not a.dry_run:
            print("staging/panel agreement:", check_staging_panel_agree(a.staging, session))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
