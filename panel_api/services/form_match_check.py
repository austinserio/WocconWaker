"""Same-word verification for comparative link review (form vs gloss collisions)."""
from __future__ import annotations

import difflib
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from woccon_reconstruction.catawba_pos import (
    POSSESSIVE_PREFIXES,
    normalize_pos,
    pos_clash,
)

STAGING_DIR = Path("woccon_language/catawba_staging")

MIN_FORM_SIM_REVIEW = 0.25
MIN_FORM_SIM_AUTO = 0.45


def fold_form(s: Optional[str]) -> str:
    if not s:
        return ""
    text = unicodedata.normalize("NFD", s)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z]", "", text.lower())


def form_similarity(a: Optional[str], b: Optional[str]) -> float:
    fa, fb = fold_form(a), fold_form(b)
    if not fa or not fb:
        return 0.0
    return difflib.SequenceMatcher(None, fa, fb).ratio()


def _effective_prefixes() -> List[Tuple[str, str]]:
    try:
        from panel_api.services.catawba_grammar_store import possessive_prefixes_from_inventory

        return possessive_prefixes_from_inventory()
    except Exception:
        return list(POSSESSIVE_PREFIXES)


def _strip_prefix(folded: str, prefixes: Optional[List[Tuple[str, str]]] = None) -> Tuple[str, Optional[str], Optional[str]]:
    for prefix, label in prefixes or _effective_prefixes():
        if folded.startswith(prefix) and len(folded) > len(prefix) + 2:
            return folded[len(prefix) :], prefix, label
    return folded, None, None


def detect_prefix_warning(
    form_a: Optional[str],
    form_b: Optional[str],
) -> Optional[Dict[str, Any]]:
    """Flag when two forms differ mainly by Catawba possessive/person prefixes."""
    fa, fb = fold_form(form_a), fold_form(form_b)
    if not fa or not fb or fa == fb:
        return None

    stem_a, pref_a, label_a = _strip_prefix(fa)
    stem_b, pref_b, label_b = _strip_prefix(fb)
    if not pref_a or not pref_b or pref_a == pref_b:
        return None

    stem_sim = form_similarity(stem_a, stem_b)
    full_sim = form_similarity(fa, fb)
    if stem_sim < 0.55 and full_sim < 0.55:
        return None

    return {
        "detected": True,
        "form_a_prefix": pref_a,
        "form_b_prefix": pref_b,
        "form_a_label": label_a,
        "form_b_label": label_b,
        "stem_similarity": round(stem_sim, 3),
        "message": (
            f"Forms differ mainly by possessive prefix "
            f"({pref_a}- = {label_a} vs {pref_b}- = {label_b}). "
            f"Shared stem similarity {stem_sim:.0%}."
        ),
    }


def _woccon_form(item: Dict[str, Any]) -> Optional[str]:
    return (
        item.get("woccon")
        or item.get("woccon_reconstituted")
        or item.get("lawson_form")
    )


def _primary_form_pair(item: Dict[str, Any]) -> Tuple[Optional[str], Optional[str], str]:
    staging = item.get("staging_catawba")
    woccon = _woccon_form(item)
    rudes = item.get("rudes_catawba")
    item_type = item.get("item_type") or ""

    if item_type in ("crosscheck", "scholar_conflict") and rudes and staging:
        return rudes, staging, "rudes_vs_staging"
    return woccon, staging, "woccon_vs_staging"


@lru_cache(maxsize=1)
def _staging_index() -> Dict[str, List[Dict[str, Any]]]:
    """Index staging entries by folded catawba form (+ source stem)."""
    index: Dict[str, List[Dict[str, Any]]] = {}
    if not STAGING_DIR.is_dir():
        return index
    for path in sorted(STAGING_DIR.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        source_stem = path.stem
        for entry in data.get("catawba_entries") or []:
            catawba = (entry.get("catawba") or "").strip()
            if not catawba:
                continue
            key = fold_form(catawba)
            row = {
                **entry,
                "source_file": source_stem,
            }
            index.setdefault(key, []).append(row)
    return index


def _source_stem_from_path(source_path: Optional[str]) -> str:
    if not source_path:
        return ""
    return Path(source_path.replace("Catawba Language_", "")).stem


def lookup_staging_gloss(
    catawba: Optional[str],
    source_path: Optional[str] = None,
) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Return (english gloss, source_excerpt, pos) for a staging attestation."""
    if not catawba:
        return None, None, None
    hits = _staging_index().get(fold_form(catawba), [])
    if not hits:
        return None, None, None

    stem = _source_stem_from_path(source_path)
    if stem:
        for hit in hits:
            if stem in hit.get("source_file", ""):
                return hit.get("english"), hit.get("source_excerpt"), hit.get("pos")

    hit = hits[0]
    return hit.get("english"), hit.get("source_excerpt"), hit.get("pos")


def _gloss_only_risk(
    item: Dict[str, Any],
    form_sim: float,
    woccon_staging_sim: float,
) -> bool:
    conf = (item.get("confidence") or "").lower()
    if conf == "gloss_only":
        return True
    match_kind = item.get("match_kind") or ""
    if match_kind.startswith("exact_gloss") and form_sim < MIN_FORM_SIM_AUTO:
        if woccon_staging_sim < MIN_FORM_SIM_AUTO:
            return True
    return False


def _pos_warning(
    woccon_pos: Optional[str],
    staging_pos: Optional[str],
) -> Optional[Dict[str, Any]]:
    wp = normalize_pos(woccon_pos)
    sp = normalize_pos(staging_pos)
    if not wp or not sp or not pos_clash(wp, sp):
        return None
    return {
        "detected": True,
        "woccon_pos": wp,
        "staging_pos": sp,
        "message": (
            f"Part-of-speech mismatch: Woccon side tagged as {wp}, "
            f"staging as {sp}. Same English gloss may label different word classes."
        ),
    }


def _confidence_label(
    *,
    form_sim: float,
    prefix_warning: Optional[Dict[str, Any]],
    pos_warning: Optional[Dict[str, Any]],
    gloss_only_risk: bool,
    woccon_staging_sim: float,
    item_confidence: Optional[str],
) -> str:
    if gloss_only_risk or (item_confidence or "").lower() == "gloss_only":
        return "risky"
    if pos_warning and pos_warning.get("detected"):
        return "risky"
    if prefix_warning and prefix_warning.get("detected"):
        if woccon_staging_sim < 0.6 or (prefix_warning.get("stem_similarity") or 0) >= 0.7:
            return "risky"
        return "low"
    if form_sim >= 0.75:
        return "high"
    if form_sim >= MIN_FORM_SIM_AUTO:
        return "medium"
    if form_sim >= MIN_FORM_SIM_REVIEW:
        return "low"
    return "risky"


def _review_prompt(
    gloss: str,
    form_a: Optional[str],
    form_b: Optional[str],
    source_gloss: Optional[str],
    prefix_warning: Optional[Dict[str, Any]],
    confidence: str,
) -> str:
    if prefix_warning and prefix_warning.get("detected"):
        return (
            f"Both sides gloss as “{gloss}”, but the forms look like different possessive "
            f"variants ({form_a} vs {form_b}). Do both forms mean the same word, "
            f"or just the same English label?"
        )
    if source_gloss and source_gloss.lower().strip(".") != gloss.lower().strip("."):
        return (
            f"The staging source gloss is “{source_gloss}” while the queue gloss is “{gloss}”. "
            f"Are {form_a} and {form_b} the same word?"
        )
    if confidence in ("risky", "low"):
        return (
            f"Do {form_a} and {form_b} mean the same word for “{gloss}”, "
            f"or is this only an English gloss collision?"
        )
    return (
        f"Do {form_a} and {form_b} look like the same word for “{gloss}”?"
    )


def build_same_word_check(item: Dict[str, Any]) -> Dict[str, Any]:
    """Compute reviewer-facing same-word metadata for one queue item."""
    gloss = item.get("gloss") or ""
    staging = item.get("staging_catawba")
    woccon = _woccon_form(item)
    rudes = item.get("rudes_catawba")
    source_path = item.get("source_path")

    form_a, form_b, comparison = _primary_form_pair(item)
    if item.get("form_similarity") is not None and comparison == "rudes_vs_staging":
        form_sim = float(item["form_similarity"])
    else:
        form_sim = form_similarity(form_a, form_b)

    woccon_staging_sim = form_similarity(woccon, staging) if woccon and staging else 0.0
    rudes_staging_sim = form_similarity(rudes, staging) if rudes and staging else None

    prefix_warning = None
    if woccon and staging:
        prefix_warning = detect_prefix_warning(woccon, staging)

    source_gloss, source_excerpt, staging_pos = lookup_staging_gloss(staging, source_path)
    woccon_pos = normalize_pos(item.get("woccon_pos"))
    if not woccon_pos:
        woccon_pos = normalize_pos(item.get("catawba_pos"))
    pos_warning = _pos_warning(woccon_pos, staging_pos or item.get("catawba_pos"))
    gloss_only = _gloss_only_risk(item, form_sim, woccon_staging_sim)
    confidence = _confidence_label(
        form_sim=form_sim,
        prefix_warning=prefix_warning,
        pos_warning=pos_warning,
        gloss_only_risk=gloss_only,
        woccon_staging_sim=woccon_staging_sim,
        item_confidence=item.get("confidence"),
    )
    review_prompt = _review_prompt(
        gloss, form_a, form_b, source_gloss, prefix_warning, confidence
    )

    return {
        "form_similarity": round(form_sim, 3),
        "comparison": comparison,
        "woccon_staging_similarity": round(woccon_staging_sim, 3) if woccon and staging else None,
        "rudes_staging_similarity": round(rudes_staging_sim, 3) if rudes_staging_sim is not None else None,
        "prefix_warning": prefix_warning,
        "pos_warning": pos_warning,
        "woccon_pos": woccon_pos,
        "staging_pos": normalize_pos(staging_pos or item.get("catawba_pos")),
        "gloss_only_risk": gloss_only,
        "source_gloss": source_gloss,
        "source_excerpt": source_excerpt,
        "review_prompt": review_prompt,
        "same_word_confidence": confidence,
    }


def same_word_stats(items: List[Dict[str, Any]]) -> Dict[str, int]:
    counts = {"high": 0, "medium": 0, "low": 0, "risky": 0}
    for item in items:
        check = item.get("same_word_check") or {}
        level = check.get("same_word_confidence")
        if level in counts:
            counts[level] += 1
    return counts
