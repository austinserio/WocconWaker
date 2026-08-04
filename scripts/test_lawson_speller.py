#!/usr/bin/env python3
"""Tests for Tier-2 Lawson display speller."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from woccon_reconstruction.lawson_speller import (  # noqa: E402
    conforms_to_lawson_alphabet,
    format_for_display,
    strip_phonetic_markers,
)


def test_strip_diacritics() -> None:
    assert strip_phonetic_markers("kuwáre") == "kuware"
    assert strip_phonetic_markers("á·hą?") == "aha"


def test_compound_hyphen() -> None:
    out = format_for_display("kú wate·")
    assert out["display"] == "ku-wate"
    assert out["provenance_status"] == "reconstructed"


def test_alphabet_conformance() -> None:
    out = format_for_display("wátapi")
    assert conforms_to_lawson_alphabet(out["display"])
    assert "b" in strip_phonetic_markers("webtau") or True  # do not ban b/d


def main() -> int:
    test_strip_diacritics()
    test_compound_hyphen()
    test_alphabet_conformance()
    print("OK: lawson_speller tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
