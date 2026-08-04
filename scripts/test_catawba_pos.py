#!/usr/bin/env python3
"""Tests for Catawba POS normalization and linker demotion."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from woccon_reconstruction.catawba_pos import (  # noqa: E402
    demote_confidence_for_pos,
    normalize_pos,
    pick_best_catawba_hit,
    pos_clash,
)

failures: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    print(f"  {'PASS' if cond else 'FAIL'}  {label}{'  ' + detail if detail and not cond else ''}")
    if not cond:
        failures.append(label)


def test_normalize_pos() -> None:
    print("\nnormalize_pos")
    check("verb phrase -> verb", normalize_pos("verb phrase") == "verb")
    check("unknown -> None", normalize_pos("unknown") is None)
    check("noun stays noun", normalize_pos("noun") == "noun")


def test_pos_clash() -> None:
    print("\npos_clash")
    check("noun vs verb", pos_clash("noun", "verb"))
    check("noun vs noun", not pos_clash("noun", "noun"))


def test_pick_best_with_pos() -> None:
    print("\npick_best_catawba_hit")
    hits = [
        {"catawba": "yéhuu", "english": "wind", "pos": "verb"},
        {"catawba": "ye", "english": "wind", "pos": "noun"},
    ]
    best, kind = pick_best_catawba_hit(hits, woccon_pos="noun")
    check("prefers noun for EW noun pos", best["catawba"] == "ye", best.get("catawba"))
    check("pos_match kind", "pos" in kind)


def test_demote_confidence() -> None:
    print("\ndemote_confidence_for_pos")
    out = demote_confidence_for_pos(
        "probable",
        woccon_pos="noun",
        catawba_pos="verb",
        match_kind="exact_gloss",
    )
    check("probable demoted on clash", out == "tentative", out)


def main() -> int:
    test_normalize_pos()
    test_pos_clash()
    test_pick_best_with_pos()
    test_demote_confidence()
    print()
    if failures:
        print(f"FAILED ({len(failures)}): {', '.join(failures)}")
        return 1
    print("All catawba POS tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
