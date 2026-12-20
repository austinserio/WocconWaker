#!/usr/bin/env python3
"""Apply panel decisions from data/catawba_link_decisions.json to the cognate seed."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from panel_api.services.apply_link_decisions import (  # noqa: E402
    DEFAULT_DECISIONS,
    DEFAULT_SEED,
    apply_decisions,
)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--decisions", type=Path, default=DEFAULT_DECISIONS)
    ap.add_argument("--seed", type=Path, default=DEFAULT_SEED)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.decisions.is_file():
        print(f"ERROR: missing {args.decisions}", file=sys.stderr)
        return 1
    if not args.seed.is_file():
        print(f"ERROR: missing {args.seed}", file=sys.stderr)
        return 1

    stats = apply_decisions(args.decisions, args.seed, dry_run=args.dry_run)
    mode = "DRY RUN" if args.dry_run else "Applied"
    print(
        f"{mode}: updated_catawba={stats['updated_catawba']} "
        f"aliases_added={stats['aliases_added']} new_rows={stats['new_rows']} "
        f"skipped={stats['skipped']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
