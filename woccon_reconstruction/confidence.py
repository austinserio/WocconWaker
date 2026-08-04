"""Deterministic confidence features and bands for reconstruction proposals."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

CONFIDENCE_BANDS = ("high", "medium", "low")
FORCE_LOW_PROJECTABILITY = frozenset({"corrupt", "fragment", "broken"})
FORCE_LOW_EVIDENCE = frozenset({"possible", "unknown", "loan"})
MORPHEME_STRATEGIES = frozenset(
    {
        "compound",
        "compound_first",
        "compound_second",
        "reduplication",
        "reduplication_first",
        "reduplication_second",
        "affixed",
    }
)
AMBIGUITY_NOTE_MARKERS = (
    "?",
    "uncertain",
    "disputed",
    "unclear",
    "corrupt",
    "fragment",
    "printer",
    "copyist",
    "error",
    "conjecture",
)


def derive_cognate_type(
    *,
    projectability: str,
    strategy: str,
    evidence_tier: Optional[str],
    english_woccon_match: Optional[str] = None,
) -> str:
    tier = (evidence_tier or "unknown").lower()
    if tier in FORCE_LOW_EVIDENCE or tier == "partial":
        return "inferred"
    if english_woccon_match in ("none", "fallback_lawson", None) and tier != "certain":
        return "inferred"
    if projectability in ("compound", "reduplicated", "affixed") or strategy in MORPHEME_STRATEGIES:
        return "morpheme"
    if projectability == "simple" and tier == "certain":
        return "direct"
    if tier in ("certain", "blend"):
        return "direct"
    return "inferred"


def _detect_input_ambiguous(
    notes: Optional[str],
    *,
    scholar_disagreement: bool = False,
) -> bool:
    if scholar_disagreement:
        return True
    text = (notes or "").lower()
    return any(marker in text for marker in AMBIGUITY_NOTE_MARKERS)


def _status_rank(status: str) -> int:
    order = {"singleton": 0, "tentative": 1, "established": 2}
    return order.get(status, -1)


def build_confidence_features(
    *,
    rules_used: List[str],
    rules_by_id: Dict[str, Dict[str, Any]],
    train_counts: Dict[str, int],
    projectability: str,
    strategy: str,
    evidence_tier: Optional[str] = None,
    notes: Optional[str] = None,
    predicted: Optional[str] = None,
    copy_source: Optional[str] = None,
    english_woccon_match: Optional[str] = None,
    scholar_disagreement: bool = False,
) -> Dict[str, Any]:
    """Build explainable confidence features for a single proposal."""
    rule_statuses: List[str] = []
    train_hits: List[int] = []
    for rid in rules_used:
        rule = rules_by_id.get(rid) or {}
        status = (rule.get("correspondence_status") or "singleton").lower()
        rule_statuses.append(status)
        train_hits.append(int(train_counts.get(rid, 0)))

    cognate_type = derive_cognate_type(
        projectability=projectability,
        strategy=strategy,
        evidence_tier=evidence_tier,
        english_woccon_match=english_woccon_match,
    )
    input_ambiguous = _detect_input_ambiguous(notes, scholar_disagreement=scholar_disagreement)
    rules_changed_form = bool(
        predicted is not None
        and copy_source is not None
        and predicted.strip() != copy_source.strip()
    )

    min_rule_status = "established"
    if not rule_statuses:
        min_rule_status = "singleton"
    else:
        min_rank = min(_status_rank(s) for s in rule_statuses)
        for status, rank in (("singleton", 0), ("tentative", 1), ("established", 2)):
            if rank == min_rank:
                min_rule_status = status
                break

    min_train_count = min(train_hits) if train_hits else 0
    mean_train_count = round(sum(train_hits) / len(train_hits), 2) if train_hits else 0.0

    return {
        "projectability": projectability,
        "strategy": strategy,
        "evidence_tier": evidence_tier,
        "cognate_type": cognate_type,
        "n_rules": len(rules_used),
        "rule_statuses": rule_statuses,
        "min_rule_status": min_rule_status,
        "min_train_count": min_train_count,
        "mean_train_count": mean_train_count,
        "rules_changed_form": rules_changed_form,
        "input_ambiguous": input_ambiguous,
        "scholar_disagreement": scholar_disagreement,
    }


def _force_low(features: Dict[str, Any]) -> bool:
    if features.get("projectability") in FORCE_LOW_PROJECTABILITY:
        return True
    if features.get("n_rules", 0) == 0:
        return True
    tier = (features.get("evidence_tier") or "").lower()
    if tier in FORCE_LOW_EVIDENCE:
        return True
    if features.get("cognate_type") == "inferred":
        return True
    if features.get("input_ambiguous"):
        return True
    if features.get("scholar_disagreement"):
        return True
    return False


def _confidence_score(features: Dict[str, Any]) -> int:
    score = 0
    min_status = features.get("min_rule_status")
    if min_status == "established":
        score += 2
    elif min_status == "tentative" and features.get("n_rules", 0) > 0:
        score += 1

    min_train = int(features.get("min_train_count") or 0)
    if min_train >= 3:
        score += 2
    elif min_train >= 2:
        score += 1

    cognate_type = features.get("cognate_type")
    if cognate_type == "direct":
        score += 2
    elif cognate_type == "morpheme":
        score += 1

    if features.get("projectability") == "simple" and features.get("strategy") == "simple":
        score += 1

    if features.get("projectability") in ("compound", "reduplicated", "affixed") or (
        features.get("strategy") in MORPHEME_STRATEGIES
    ):
        score -= 1

    return score


def band_from_features(features: Dict[str, Any]) -> str:
    """Map confidence features to high / medium / low band."""
    if _force_low(features):
        return "low"

    score = _confidence_score(features)
    if (
        score >= 6
        and features.get("projectability") == "simple"
        and features.get("min_rule_status") == "established"
        and int(features.get("min_train_count") or 0) >= 2
        and features.get("cognate_type") == "direct"
    ):
        return "high"
    if score >= 3:
        return "medium"
    return "low"


def score_confidence(
    *,
    rules_used: List[str],
    rules_by_id: Dict[str, Dict[str, Any]],
    train_counts: Dict[str, int],
    projectability: str,
    strategy: str,
    evidence_tier: Optional[str] = None,
    notes: Optional[str] = None,
    predicted: Optional[str] = None,
    copy_source: Optional[str] = None,
    english_woccon_match: Optional[str] = None,
    scholar_disagreement: bool = False,
) -> Dict[str, Any]:
    """Return confidence_features and confidence_band for a proposal."""
    features = build_confidence_features(
        rules_used=rules_used,
        rules_by_id=rules_by_id,
        train_counts=train_counts,
        projectability=projectability,
        strategy=strategy,
        evidence_tier=evidence_tier,
        notes=notes,
        predicted=predicted,
        copy_source=copy_source,
        english_woccon_match=english_woccon_match,
        scholar_disagreement=scholar_disagreement,
    )
    return {
        "confidence_features": features,
        "confidence_band": band_from_features(features),
        "confidence_score": _confidence_score(features),
    }
