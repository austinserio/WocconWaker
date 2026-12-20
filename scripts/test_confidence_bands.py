#!/usr/bin/env python3
"""Unit tests for reconstruction confidence bands."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from woccon_reconstruction.confidence import (  # noqa: E402
    band_from_features,
    build_confidence_features,
    score_confidence,
)
from woccon_reconstruction.scoring import aggregate_metrics_by_band, score_row_with_baseline  # noqa: E402


def _rule(rule_id: str, status: str = "established") -> dict:
    return {"id": rule_id, "correspondence_status": status}


def test_force_low_broken_projectability() -> None:
    out = score_confidence(
        rules_used=["r1"],
        rules_by_id={"r1": _rule("r1")},
        train_counts={"r1": 3},
        projectability="broken",
        strategy="broken",
        evidence_tier="certain",
    )
    assert out["confidence_band"] == "low"


def test_force_low_zero_rules() -> None:
    out = score_confidence(
        rules_used=[],
        rules_by_id={},
        train_counts={},
        projectability="simple",
        strategy="simple",
        evidence_tier="certain",
    )
    assert out["confidence_band"] == "low"


def test_force_low_inferred_evidence() -> None:
    out = score_confidence(
        rules_used=["r1"],
        rules_by_id={"r1": _rule("r1")},
        train_counts={"r1": 3},
        projectability="simple",
        strategy="simple",
        evidence_tier="possible",
    )
    assert out["confidence_band"] == "low"
    assert out["confidence_features"]["cognate_type"] == "inferred"


def test_high_band_simple_established() -> None:
    out = score_confidence(
        rules_used=["r1", "r2"],
        rules_by_id={"r1": _rule("r1"), "r2": _rule("r2")},
        train_counts={"r1": 4, "r2": 3},
        projectability="simple",
        strategy="simple",
        evidence_tier="certain",
        predicted="kus",
        copy_source="kus",
    )
    assert out["confidence_band"] == "high"
    assert out["confidence_features"]["cognate_type"] == "direct"


def test_medium_band_tentative_rules() -> None:
    out = score_confidence(
        rules_used=["r1"],
        rules_by_id={"r1": _rule("r1", "tentative")},
        train_counts={"r1": 2},
        projectability="simple",
        strategy="simple",
        evidence_tier="certain",
        predicted="kusa",
        copy_source="kus",
    )
    assert out["confidence_band"] == "medium"


def test_input_ambiguity_from_notes() -> None:
    features = build_confidence_features(
        rules_used=["r1"],
        rules_by_id={"r1": _rule("r1")},
        train_counts={"r1": 4},
        projectability="simple",
        strategy="simple",
        evidence_tier="certain",
        notes="Lawson spelling uncertain (?)",
    )
    assert features["input_ambiguous"] is True
    assert band_from_features(features) == "low"


def test_band_aggregation_coverage_sums_to_one() -> None:
    results = []
    for band, exact in (("high", True), ("high", False), ("medium", True), ("low", False)):
        tier = score_row_with_baseline("kus" if exact else "xxx", "kus", copy_source="kus")
        results.append(
            {
                "confidence_band": band,
                "predicted": "kus" if exact else "xxx",
                "target": "kus",
                "target_phonetic": "kus",
                "catawba_form": "kus",
                "baseline_prediction": "kus",
                "tier_phonetic": tier,
            }
        )
    by_band = aggregate_metrics_by_band(results, eval_size=len(results), tier_field="tier_phonetic")
    coverage_sum = sum(by_band[b]["coverage"] for b in by_band)
    assert abs(coverage_sum - 1.0) < 1e-6
    assert by_band["high"]["precision_exact"] == 0.5
    assert by_band["high"]["count"] == 2


def main() -> int:
    test_force_low_broken_projectability()
    test_force_low_zero_rules()
    test_force_low_inferred_evidence()
    test_high_band_simple_established()
    test_medium_band_tentative_rules()
    test_input_ambiguity_from_notes()
    test_band_aggregation_coverage_sums_to_one()
    print("OK: confidence band tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
