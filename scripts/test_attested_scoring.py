#!/usr/bin/env python3
"""Unit tests for attested-tier holdout scoring."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from woccon_reconstruction.lawson_speller import resolve_display_form  # noqa: E402
from woccon_reconstruction.scoring import score_attested_row  # noqa: E402


def test_tier1_display_uses_lawson_spelling() -> None:
    out = resolve_display_form(
        "kus",
        lawson_attested="cose",
        phonetic_target="kus",
        phonetic_exact=True,
    )
    assert out["display"] == "cose"
    assert out["provenance_status"] == "attested"


def test_tier2_display_strips_phonetic() -> None:
    out = resolve_display_form(
        "íti tirú",
        lawson_attested="itte terraugh",
        phonetic_target="íti trú",
        phonetic_exact=False,
    )
    assert out["display"] == "iti-tiru"
    assert out["provenance_status"] == "reconstructed"


def test_score_attested_uses_display_not_phonemic() -> None:
    scored = score_attested_row(
        "ruhiyu",
        "rooeyaw",
        display="rooeyaw",
        copy_source="bu-hi hiyu",
    )
    assert scored["attested_tier_label"] == "exact"
    assert scored["tier_attested_phonemic"]["label"] == "miss"


def test_score_attested_compound_partial() -> None:
    scored = score_attested_row(
        "íti tirú",
        "itte terraugh",
        display="iti-tiru",
        copy_source="iti tirú",
    )
    assert scored["attested_tier_label"] == "partial"


def test_score_attested_strip_fallback() -> None:
    scored = score_attested_row("cose", "cose", display="cose")
    assert scored["attested_tier_label"] == "exact"


def main() -> int:
    test_tier1_display_uses_lawson_spelling()
    test_tier2_display_strips_phonetic()
    test_score_attested_uses_display_not_phonemic()
    test_score_attested_compound_partial()
    test_score_attested_strip_fallback()
    print("OK: attested scoring tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
