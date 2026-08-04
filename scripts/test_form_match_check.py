#!/usr/bin/env python3
"""Unit tests for same-word verification on comparative link queue items."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from panel_api.services.form_match_check import build_same_word_check  # noqa: E402

failures: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    print(f"  {'PASS' if cond else 'FAIL'}  {label}{'  ' + detail if detail and not cond else ''}")
    if not cond:
        failures.append(label)


def test_eye_prefix_collision() -> None:
    print("\nEye: neetooh (my) vs heetoooh (his) — gloss collision risk")
    item = {
        "item_type": "crosscheck",
        "gloss": "Eye",
        "woccon": "neetooh",
        "lawson_form": "neetooh",
        "rudes_catawba": "heetoooh",
        "staging_catawba": "heetoooh",
        "source_path": "Catawba Language_Gallatin-ArchaeologiaAmericana-Vol2-1836.pdf",
        "match_kind": "exact_gloss+scholar_agree",
        "form_similarity": 1.0,
        "confidence": "certain",
    }
    check_result = build_same_word_check(item)

    check(
        "flags risky or low confidence",
        check_result["same_word_confidence"] in ("risky", "low"),
        check_result["same_word_confidence"],
    )
    pw = check_result.get("prefix_warning") or {}
    check("prefix_warning detected", pw.get("detected") is True)
    check(
        "mentions possessive prefixes",
        "prefix" in (pw.get("message") or "").lower(),
        pw.get("message"),
    )
    check(
        "woccon vs staging similarity below scholar-agree illusion",
        (check_result.get("woccon_staging_similarity") or 0) < 1.0,
    )
    check("review_prompt asks same-word question", "same word" in check_result["review_prompt"].lower())


def test_corn_high_confidence() -> None:
    print("\nCorn: kus ~ kús — likely same word")
    item = {
        "item_type": "crosscheck",
        "gloss": "Corn",
        "woccon": "cose",
        "woccon_pos": "noun",
        "rudes_catawba": "kus",
        "staging_catawba": "kús",
        "catawba_pos": "noun",
        "source_path": "Catawba Language_Gatschet-GrammaticSketchOfTheCatawbaLanguage-1900.pdf",
        "match_kind": "exact_gloss+scholar_agree",
        "form_similarity": 1.0,
        "confidence": "certain",
    }
    check_result = build_same_word_check(item)

    check("high confidence", check_result["same_word_confidence"] == "high")
    check("strong rudes vs staging match", (check_result.get("form_similarity") or 0) >= 0.99)
    check("no prefix warning", not (check_result.get("prefix_warning") or {}).get("detected"))
    check("not gloss-only risk", check_result.get("gloss_only_risk") is False)


def test_pos_clash_demotion() -> None:
    print("\nPOS clash: noun gloss vs verb staging")
    item = {
        "item_type": "new_cognate",
        "gloss": "wind",
        "woccon": "yuh",
        "woccon_pos": "noun",
        "staging_catawba": "yéhuu",
        "catawba_pos": "verb",
        "source_path": "Catawba Language_Dutta-Kaufman-AnotherCatawbaLexicon-2020.pdf",
        "match_kind": "exact_gloss+pos_match",
        "form_similarity": 0.35,
        "confidence": "tentative",
        "pos_clash": True,
    }
    check_result = build_same_word_check(item)
    check("pos clash risky", check_result["same_word_confidence"] == "risky")
    pw = check_result.get("pos_warning") or {}
    check("pos_warning detected", pw.get("detected") is True)


def main() -> int:
    test_eye_prefix_collision()
    test_corn_high_confidence()
    test_pos_clash_demotion()
    print()
    if failures:
        print(f"FAILED ({len(failures)}): {', '.join(failures)}")
        return 1
    print("All same-word checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
