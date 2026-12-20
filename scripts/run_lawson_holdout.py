#!/usr/bin/env python3
"""Run Lawson holdout evaluation with tiered scoring and rule-generality audit."""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Set

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from woccon_reconstruction.alignment import align_pair  # noqa: E402
from woccon_reconstruction.comparative_utils import (  # noqa: E402
    DEFAULT_DICTIONARY,
    DEFAULT_REGISTRY,
    load_dictionary,
    load_registry,
    registry_rules,
)
from woccon_reconstruction.english_woccon import (  # noqa: E402
    build_dictionary_gloss_index,
    build_gloss_index,
    load_english_woccon,
    norm_pronunciation,
    resolve_attested_form,
)
from woccon_reconstruction.lawson_speller import resolve_display_form  # noqa: E402
from woccon_reconstruction.confidence import score_confidence  # noqa: E402
from woccon_reconstruction.morphology import (  # noqa: E402
    project_compound,
    project_reduplicated,
    trim_catawba_extra_morpheme,
)
from woccon_reconstruction.orthography import repair_ocr, strip_parenthetical_for_scoring  # noqa: E402
from woccon_reconstruction.proposer import (  # noqa: E402
    filter_rules_by_recurrence,
    project_c_to_w,
    project_c_to_w_nbest,
)
from woccon_reconstruction.recurrence import _train_segment_score  # noqa: E402
from woccon_reconstruction.scoring import (  # noqa: E402
    SMALL_SAMPLE_THRESHOLD,
    ablation_table,
    aggregate_metrics,
    aggregate_metrics_by_band,
    attested_tier_summary,
    rule_generality_audit,
    score_attested_row,
    score_row_with_baseline,
)

DEFAULT_SPLIT = ROOT / "data/lawson_holdout_split.json"
DEFAULT_OUT = ROOT / "data/holdout_report.json"


def _eval_ids(split: Dict[str, Any], split_name: str) -> Set[str]:
    if split_name == "train":
        return set(split.get("train_ids") or [])
    if split_name == "dev":
        return set(split.get("dev_ids") or split.get("holdout_ids") or [])
    if split_name == "test":
        return set(split.get("test_ids") or split.get("holdout_ids") or [])
    return set(split.get("holdout_ids") or split.get("test_ids") or [])


def _project_item(
    item: Dict[str, Any],
    rules: List[Dict[str, Any]],
    morph_rules: List[Dict[str, Any]],
    *,
    rules_by_id: Dict[str, Dict[str, Any]],
    train_counts: Dict[str, int],
) -> Dict[str, Any]:
    raw_c_form = repair_ocr(item.get("catawba_form") or "")
    morph_target = repair_ocr(
        item.get("target_phonetic")
        or item.get("woccon_reconstituted")
        or item.get("lawson_attested")
        or ""
    )
    score_target = repair_ocr(
        item.get("english_woccon_target")
        or item.get("lawson_attested")
        or item.get("lawson_form")
        or ""
    )
    phonetic_target = repair_ocr(
        item.get("target_phonetic") or item.get("woccon_reconstituted") or ""
    )
    pronunciation_target = (item.get("english_woccon_pronunciation") or "").strip() or None
    bucket = item.get("projectability") or "simple"
    notes = item.get("notes")
    # Rudes flags trailing Catawba morphemes absent from the Woccon cognate.
    c_form = trim_catawba_extra_morpheme(raw_c_form, notes)

    def _proj(cf: str):
        r = project_c_to_w_nbest(cf, rules, n_best=3)
        return r.candidates[0] if r.candidates else cf, r.rules_used

    if bucket == "compound":
        predicted, rules_used, strategy = project_compound(
            c_form, morph_target, notes, _proj, morph_rules=morph_rules
        )
        nbest = [predicted]
    elif bucket == "reduplicated":
        predicted, rules_used, strategy = project_reduplicated(c_form, morph_target, _proj)
        nbest = [predicted]
    elif bucket in ("corrupt", "fragment", "broken"):
        predicted, rules_used, strategy = c_form, [], bucket
        nbest = [c_form]
    else:
        result = project_c_to_w_nbest(c_form, rules, n_best=3)
        predicted = result.candidates[0] if result.candidates else c_form
        rules_used = result.rules_used
        strategy = "simple"
        nbest = result.candidates

    tier = score_row_with_baseline(predicted, score_target, copy_source=c_form)
    phonetic_for_score = strip_parenthetical_for_scoring(phonetic_target) or phonetic_target
    tier_phonetic = score_row_with_baseline(
        predicted, phonetic_for_score, copy_source=c_form
    )
    tier_pronunciation = None
    if pronunciation_target:
        # Compare against the community guide with hyphens stripped.
        tier_pronunciation = score_row_with_baseline(
            norm_pronunciation(predicted),
            norm_pronunciation(pronunciation_target),
            copy_source=norm_pronunciation(c_form),
        )
    attested = item.get("english_woccon_match") not in ("fallback_lawson", "none", None)
    display = resolve_display_form(
        predicted,
        lawson_attested=score_target if attested else None,
        phonetic_target=phonetic_target,
        phonetic_exact=bool(tier_phonetic.get("exact_normalized")),
    )
    tier_attested_bypass = None
    if attested and score_target:
        tier_attested_bypass = score_row_with_baseline(score_target, score_target, copy_source=c_form)
    confidence = score_confidence(
        rules_used=rules_used,
        rules_by_id=rules_by_id,
        train_counts=train_counts,
        projectability=bucket,
        strategy=strategy,
        evidence_tier=item.get("evidence_tier"),
        notes=notes,
        predicted=predicted,
        copy_source=c_form,
        english_woccon_match=item.get("english_woccon_match"),
    )
    return {
        "cognate_id": item.get("cognate_id"),
        "gloss": item.get("gloss"),
        "catawba_form": c_form,
        "catawba_form_raw": raw_c_form,
        "target": score_target,
        "target_phonetic": phonetic_target,
        "target_pronunciation": pronunciation_target,
        "english_woccon_match": item.get("english_woccon_match"),
        "evidence_tier": item.get("evidence_tier"),
        "predicted_phonetic": predicted,
        "predicted_display": display.get("display"),
        "display_provenance": display.get("provenance_status"),
        "display_strategy": display.get("strategy"),
        "predicted": predicted,
        "baseline_prediction": c_form,
        "candidates": nbest,
        "score": tier_phonetic["label"],
        "tier": tier,
        "tier_phonetic": tier_phonetic,
        "tier_pronunciation": tier_pronunciation,
        "tier_attested_bypass": tier_attested_bypass,
        "is_attested_tier1": attested,
        "rules_used": rules_used,
        "projectability": bucket,
        "strategy": strategy,
        **confidence,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", type=Path, default=DEFAULT_SPLIT)
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--eval-split",
        choices=("dev", "test", "train"),
        default="dev",
        help="Which partition to score (test requires --final)",
    )
    parser.add_argument(
        "--final",
        action="store_true",
        help="Allow scoring locked test set (records checksum)",
    )
    parser.add_argument(
        "--min-recurrence",
        type=int,
        default=1,
        help="Firing-count precondition; the ablation gate does the real filtering",
    )
    parser.add_argument(
        "--no-ablation-gate",
        action="store_true",
        help="Use recurrence-only gate (debug)",
    )
    args = parser.parse_args()

    split = json.loads(args.split.read_text(encoding="utf-8"))
    if args.eval_split == "test" and not args.final:
        print(
            "ERROR: scoring test split requires --final (locked test set)",
            file=sys.stderr,
        )
        return 1

    registry = load_registry(args.registry)
    all_rules = registry_rules(registry)
    morph_rules = [r for r in all_rules if r.get("rule_kind") == "morphological_wc"]
    items = {r["cognate_id"]: r for r in split.get("items") or []}
    train_ids = set(split.get("train_ids") or [])
    train_items = [items[i] for i in train_ids if i in items]

    admitted, rejected, train_counts = filter_rules_by_recurrence(
        all_rules,
        train_items,
        align_pair,
        min_count=args.min_recurrence,
        use_ablation=not args.no_ablation_gate,
    )

    def _score_train(rows: List[Dict[str, Any]], rules: List[Dict[str, Any]]) -> float:
        return _train_segment_score(rows, rules, project_c_to_w)

    rule_ablation, train_seg_full = ablation_table(
        admitted,
        train_items,
        _score_train,
        train_counts=train_counts,
    )
    rules_by_id = {r["id"]: r for r in admitted if r.get("id")}

    eval_ids = _eval_ids(split, args.eval_split)
    ew_index = build_gloss_index(load_english_woccon())
    dict_index = build_dictionary_gloss_index(load_dictionary(DEFAULT_DICTIONARY))
    results: List[Dict[str, Any]] = []
    rule_hits: Counter[str] = Counter()
    rule_misses: Counter[str] = Counter()

    for cid in sorted(eval_ids):
        item = items.get(cid)
        if not item:
            continue
        row = _project_item(
            item,
            admitted,
            morph_rules,
            rules_by_id=rules_by_id,
            train_counts=train_counts,
        )
        lawson_hint = item.get("lawson_form") or item.get("lawson_attested")
        attested_form, attested_available, attested_match_kind = resolve_attested_form(
            item.get("gloss"),
            ew_index,
            dict_index,
            lawson_hint=lawson_hint,
        )
        row.update(
            score_attested_row(
                row.get("predicted", ""),
                attested_form if attested_available else None,
                copy_source=row.get("catawba_form"),
                display=row.get("predicted_display"),
            )
        )
        row["attested_match_kind"] = attested_match_kind
        results.append(row)
        for rid in row.get("rules_used") or []:
            phon_tier = row.get("tier_phonetic") or {}
            if phon_tier.get("label") in ("exact", "partial"):
                rule_hits[rid] += 1
            else:
                rule_misses[rid] += 1

    metrics_english_woccon = aggregate_metrics(results, bucket="simple", headline=True)
    metrics_all_phonetic = aggregate_metrics(results, tier_field="tier_phonetic")
    metrics_phonetic = aggregate_metrics(results, bucket="simple", tier_field="tier_phonetic", headline=True)
    metrics_phonetic_simple = metrics_phonetic
    pron_rows = [r for r in results if r.get("tier_pronunciation")]
    metrics_pronunciation = aggregate_metrics(pron_rows, tier_field="tier_pronunciation")
    attested_rows = [r for r in results if r.get("tier_attested_bypass")]
    metrics_attested_bypass = aggregate_metrics(attested_rows, tier_field="tier_attested_bypass")
    attested_available_rows = [r for r in results if r.get("attested_available")]
    metrics_attested = aggregate_metrics(attested_available_rows, tier_field="tier_attested")
    attested_summary = attested_tier_summary(results)
    by_bucket = {
        b: aggregate_metrics([r for r in results if r.get("projectability") == b], tier_field="tier_phonetic")
        for b in sorted({r.get("projectability") for r in results})
    }
    by_confidence_band = aggregate_metrics_by_band(
        results,
        eval_size=len(results),
        tier_field="tier_phonetic",
    )

    headline = metrics_phonetic if metrics_phonetic.get("headline_eligible") else metrics_all_phonetic
    gate_threshold = 0.05
    value_added = headline.get("value_added_segment", 0.0)
    gate_pass = value_added >= gate_threshold and headline.get("count", 0) >= SMALL_SAMPLE_THRESHOLD

    generality = rule_generality_audit(results, train_counts, rejected)

    per_rule: List[Dict[str, Any]] = []
    for rid in sorted(set(rule_hits) | set(rule_misses)):
        per_rule.append(
            {
                "rule_id": rid,
                "train_count": train_counts.get(rid, 0),
                "hits": rule_hits[rid],
                "misses": rule_misses[rid],
            }
        )

    report = {
        "version": 6,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "eval_split": args.eval_split,
        "final_run": args.final,
        "test_checksum": split.get("test_checksum"),
        "eval_size": len(results),
        "target_primary": "rudes_phonetic",
        "target_diagnostic": "english_woccon",
        "english_woccon_matched": sum(
            1 for r in results if r.get("english_woccon_match") not in ("fallback_lawson", "none")
        ),
        "attested_tier1_count": sum(1 for r in results if r.get("is_attested_tier1")),
        "rules_admitted": len(admitted),
        "rules_rejected": len(rejected),
        "train_segment_score": round(train_seg_full, 4),
        "rule_ablation": rule_ablation,
        "metrics": {
            **metrics_all_phonetic,
            "headline": headline,
            "gate_threshold_value_added_segment": gate_threshold,
            "gate_pass_value_added": gate_pass,
        },
        "metrics_english_woccon": metrics_english_woccon,
        "metrics_phonetic": metrics_all_phonetic,
        "metrics_phonetic_simple": metrics_phonetic_simple,
        "metrics_pronunciation": metrics_pronunciation,
        "metrics_attested_bypass": metrics_attested_bypass,
        "metrics_attested": metrics_attested,
        "attested_tier_summary": attested_summary,
        "metrics_by_bucket": by_bucket,
        "metrics_by_confidence_band": by_confidence_band,
        "rule_generality": generality,
        "per_rule": per_rule,
        "results": results,
        "documented_failure_example": next(
            (
                r
                for r in results
                if (r.get("tier_phonetic") or {}).get("label") == "miss"
                and r.get("projectability") == "simple"
            ),
            next((r for r in results if (r.get("tier_phonetic") or {}).get("label") == "miss"), None),
        ),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {args.out}")
    ew_headline = metrics_english_woccon
    print(
        f"Eval={args.eval_split} n={len(results)} "
        f"[Rudes phonetic GATE] seg={headline.get('segment_accuracy', 0):.1%} "
        f"baseline={headline.get('baseline_segment_accuracy', 0):.1%} "
        f"value_added={value_added:+.1%} "
        f"whole_exact={headline.get('accuracy_exact', 0):.1%} "
        f"gate={'PASS' if gate_pass else 'FAIL'}"
    )
    print(
        f"  [English-Woccon diagnostic] seg={ew_headline.get('segment_accuracy', 0):.1%} "
        f"whole_exact={ew_headline.get('accuracy_exact', 0):.1%}"
    )
    if metrics_attested.get("count"):
        print(
            f"  [Attested tier] available={attested_summary.get('available')} "
            f"exact={attested_summary.get('exact')} "
            f"partial={attested_summary.get('partial')} "
            f"miss={attested_summary.get('miss')} "
            f"seg={metrics_attested.get('segment_accuracy', 0):.1%} "
            f"whole_exact={metrics_attested.get('accuracy_exact', 0):.1%}"
        )
    if metrics_attested_bypass.get("count"):
        print(
            f"  [Tier-1 attested bypass] n={metrics_attested_bypass.get('count')} "
            f"whole_exact={metrics_attested_bypass.get('accuracy_exact', 0):.1%} (product ceiling)"
        )
    if metrics_pronunciation.get("count"):
        print(
            f"  [Pronunciation guide] n={metrics_pronunciation.get('count')} "
            f"seg={metrics_pronunciation.get('segment_accuracy', 0):.1%} "
            f"whole_exact={metrics_pronunciation.get('accuracy_exact', 0):.1%}"
        )
    print(
        f"  rules={len(admitted)}/{len(all_rules)} "
        f"english_woccon_matched={report['english_woccon_matched']}/{len(results)} "
        f"attested_tier1={report['attested_tier1_count']}"
    )
    print(f"  rows changed by rules: {headline.get('rows_changed_by_rules', 0)}/{headline.get('count', 0)}")
    if headline.get("no_rule_applicable_warning"):
        print(f"  NOTE: {headline['no_rule_applicable_warning']}")
    d_n = headline.get("discriminative_count", 0)
    if d_n:
        print(
            f"  discriminative subset (copy imperfect): n={d_n} "
            f"seg={headline.get('discriminative_segment_accuracy', 0):.1%} "
            f"baseline={headline.get('discriminative_baseline_segment_accuracy', 0):.1%} "
            f"value_added={headline.get('discriminative_value_added', 0):+.1%}"
        )
    else:
        print("  discriminative subset: 0 rows — copy is already perfect, no rule signal measurable")
    if headline.get("small_sample_warning"):
        print(f"WARNING: {headline['small_sample_warning']}")
    high_band = by_confidence_band.get("high") or {}
    medium_band = by_confidence_band.get("medium") or {}
    low_band = by_confidence_band.get("low") or {}
    print(
        f"  [Calibration] high: coverage={high_band.get('coverage', 0):.1%} "
        f"precision_exact={high_band.get('precision_exact', 0):.1%} "
        f"n={high_band.get('count', 0)}"
    )
    print(
        f"  [Calibration] medium: coverage={medium_band.get('coverage', 0):.1%} "
        f"precision_exact={medium_band.get('precision_exact', 0):.1%} "
        f"n={medium_band.get('count', 0)}"
    )
    print(
        f"  [Calibration] low: coverage={low_band.get('coverage', 0):.1%} "
        f"precision_exact={low_band.get('precision_exact', 0):.1%} "
        f"n={low_band.get('count', 0)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
