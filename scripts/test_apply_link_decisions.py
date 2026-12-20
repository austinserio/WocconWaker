#!/usr/bin/env python3
"""Verify comparative-link approval keeps Rudes primary and adds staging as alias."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from panel_api.services.apply_link_decisions import apply_decision_record  # noqa: E402

failures: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    print(f"  {'PASS' if cond else 'FAIL'}  {label}{'  ' + detail if detail and not cond else ''}")
    if not cond:
        failures.append(label)


def _load_seed(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _row_by_id(envelope: dict, seed_id: str) -> dict:
    for row in envelope.get("sets") or []:
        if row.get("id") == seed_id:
            return row
    raise KeyError(seed_id)


def test_crosscheck_keeps_primary() -> None:
    print("\ncrosscheck on existing Rudes primary (Two-like)")
    with tempfile.TemporaryDirectory() as tmp:
        seed_path = Path(tmp) / "seed.json"
        envelope = {
            "version": 1,
            "sets": [
                {
                    "id": "rudes2000_app1_054",
                    "gloss": "two",
                    "lawson_form": "Num-perre",
                    "woccon_reconstituted": "napari",
                    "catawba_form": "nápari",
                }
            ],
        }
        seed_path.write_text(json.dumps(envelope, indent=2), encoding="utf-8")

        record = {
            "seed_id": "rudes2000_app1_054",
            "gloss": "two",
            "woccon": "Num-perre",
            "staging_catawba": "Nau-pa-re",
            "source": "Mills-StatisticsOfSouthCarolina-1826",
            "decision": "approved",
        }
        stats = apply_decision_record(record, seed_path=seed_path)
        row = _row_by_id(_load_seed(seed_path), "rudes2000_app1_054")

        check("primary stays Rudes nápari", row.get("catawba_form") == "nápari")
        aliases = row.get("catawba_aliases") or []
        alias_forms = [a.get("form") for a in aliases if isinstance(a, dict)]
        check("staging added as alias", "Nau-pa-re" in alias_forms)
        check("no updated_catawba stat", stats["updated_catawba"] == 0)
        check("alias stat incremented", stats["aliases_added"] == 1)


def test_seed_gap_fills_primary() -> None:
    print("\nseed gap fills empty primary")
    with tempfile.TemporaryDirectory() as tmp:
        seed_path = Path(tmp) / "seed.json"
        envelope = {
            "version": 1,
            "sets": [
                {
                    "id": "gap_row_1",
                    "gloss": "testgap",
                    "lawson_form": "Foo",
                    "woccon_reconstituted": "foo",
                    "catawba_form": "",
                }
            ],
        }
        seed_path.write_text(json.dumps(envelope, indent=2), encoding="utf-8")

        record = {
            "seed_id": "gap_row_1",
            "gloss": "testgap",
            "woccon": "Foo",
            "staging_catawba": "bar",
            "source": "TestSource",
            "decision": "approved",
        }
        stats = apply_decision_record(record, seed_path=seed_path)
        row = _row_by_id(_load_seed(seed_path), "gap_row_1")

        check("empty primary filled", row.get("catawba_form") == "bar")
        check("updated_catawba stat", stats["updated_catawba"] == 1)


def main() -> int:
    test_crosscheck_keeps_primary()
    test_seed_gap_fills_primary()
    if failures:
        print(f"\n{len(failures)} failure(s):", ", ".join(failures))
        return 1
    print("\nAll apply_link_decisions checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
