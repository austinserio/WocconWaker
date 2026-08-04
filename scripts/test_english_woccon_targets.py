#!/usr/bin/env python3
"""Smoke tests for English-Woccon holdout target matching."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from woccon_reconstruction.english_woccon import (  # noqa: E402
    build_dictionary_gloss_index,
    build_gloss_index,
    enrich_pool_item,
    load_english_woccon,
    lookup_by_gloss,
    norm_gloss,
    norm_pronunciation,
    resolve_attested_form,
)
from woccon_reconstruction.comparative_utils import DEFAULT_DICTIONARY, load_dictionary  # noqa: E402


def test_norm_gloss() -> None:
    assert norm_gloss("All/That's all") == "all/that s all"
    assert norm_gloss("Black or Blue, idem.") == "black or blue idem"


def test_lookup() -> None:
    index = build_gloss_index(load_english_woccon())
    row, kind = lookup_by_gloss("corn", index)
    assert row is not None
    assert row.get("woccon") == "cose"
    assert kind == "exact_gloss"


def test_enrich() -> None:
    index = build_gloss_index(load_english_woccon())
    enriched = enrich_pool_item(
        {
            "gloss": "corn",
            "lawson_form": "Cose",
            "woccon_reconstituted": "kus",
            "catawba_form": "kus",
        },
        index,
    )
    assert enriched["english_woccon_target"] == "cose"
    assert enriched["target_phonetic"] == "kus"


def test_pronunciation_norm() -> None:
    assert norm_pronunciation("rue-sa-may") == "ruesamay"


def test_attested_tier_holdout_glosses() -> None:
    ew_index = build_gloss_index(load_english_woccon())
    dict_index = build_dictionary_gloss_index(load_dictionary(DEFAULT_DICTIONARY))
    cases = [
        ("boulder", None, "itte terraugh"),
        ("give it to me", None, "mothei"),
        ("item 22", "Rooeyaw", "rooeyaw"),
        ("soft", None, "roosomme"),
        ("louse", None, "eppesyau"),
    ]
    for gloss, lawson, expected in cases:
        form, available, _kind = resolve_attested_form(
            gloss, ew_index, dict_index, lawson_hint=lawson
        )
        assert available, f"attested unavailable for gloss={gloss!r}"
        assert form == expected, f"gloss={gloss!r}: got {form!r}, expected {expected!r}"


def main() -> int:
    test_norm_gloss()
    test_lookup()
    test_enrich()
    test_pronunciation_norm()
    test_attested_tier_holdout_glosses()
    print("OK: english_woccon holdout target tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
