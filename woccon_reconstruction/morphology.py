"""Morphological projection: compounds and reduplication."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from woccon_reconstruction.orthography import normalize_for_scoring, repair_ocr

_RU_PREFIX_RULE = "rudes_c_zero_to_w_r_initial"
_RU_PREFIX = re.compile(r"^ru", re.I)
_BU_PREFIX = re.compile(r"^bu(?:-|$)", re.I)


def split_compound_from_notes(notes: Optional[str]) -> List[str]:
    """Extract Catawba morpheme hints from Rudes 'plus' notes."""
    if not notes:
        return []
    parts: List[str] = []
    for m in re.finditer(r"plus\s+([^\s';\(]+)", notes, re.I):
        parts.append(m.group(1).strip("'\"·"))
    return parts


# Rudes flags a trailing Catawba morpheme absent from the Woccon cognate.
# OCR hyphenates across line breaks, so "sepa- rate" must match too.
_CATAWBA_EXTRA_MORPHEME = re.compile(
    r"final syllable of the Catawba word is a sepa\-?\s*rate morpheme",
    re.I,
)
_VOWELS = "aeiouyąęįųáéíóúàèìòùâêîôûäëïöüɩ"


def has_catawba_extra_morpheme(notes: Optional[str]) -> bool:
    return bool(notes) and bool(_CATAWBA_EXTRA_MORPHEME.search(notes))


def trim_final_syllable(form: str) -> str:
    """
    Drop the trailing syllable (onset + nucleus + coda).

    Used when Rudes states the final Catawba syllable is a separate morpheme,
    e.g. wydka ? -> wyd, itá kče -> iták (compact itákče -> iták).
    """
    text = repair_ocr(form).strip()
    if not text:
        return form
    parts = text.split()
    if len(parts) >= 2 and re.match(r"^[?·\.]+$", parts[-1]):
        compact = re.sub(r"\s+", "", text)
    elif len(parts) >= 2:
        compact_try = re.sub(r"\s+", "", text)
        if len([i for i, ch in enumerate(compact_try) if ch.lower() in _VOWELS]) >= 2:
            compact = compact_try
        else:
            return " ".join(parts[:-1])
    else:
        compact = re.sub(r"\s+", "", text)
    if len(compact) < 2:
        return compact

    vowel_idxs = [i for i, ch in enumerate(compact) if ch.lower() in _VOWELS]
    if not vowel_idxs:
        return compact

    lv = vowel_idxs[-1]
    if len(vowel_idxs) >= 2:
        pv = vowel_idxs[-2]
        onset_start = pv + 1
        while onset_start < lv and compact[onset_start].lower() in _VOWELS:
            onset_start += 1
        # Skip one coda consonant of the stem when another consonant precedes the final nucleus.
        if (
            onset_start < lv
            and compact[onset_start].lower() not in _VOWELS
            and onset_start + 1 < lv
            and compact[onset_start + 1].lower() not in _VOWELS
        ):
            onset_start += 1
        return compact[:onset_start] if onset_start > 0 else compact

    onset_start = lv
    while onset_start > 0 and compact[onset_start - 1].lower() not in _VOWELS:
        onset_start -= 1
    return compact[:onset_start] if onset_start > 0 else compact


def trim_catawba_extra_morpheme(catawba_form: str, notes: Optional[str]) -> str:
    """Return Catawba form with Rudes-flagged trailing morpheme removed."""
    if not has_catawba_extra_morpheme(notes):
        return catawba_form
    return trim_final_syllable(catawba_form)


def detect_reduplication(catawba: str, woccon: str) -> Optional[str]:
    """
    If Woccon looks like reduplicated Catawba stem, return projected form.
    e.g. wa? -> wá?wawa
    """
    c = repair_ocr(catawba)
    w = repair_ocr(woccon)
    c_stem = re.sub(r"[^\w?ą]", "", c.lower())
    w_clean = re.sub(r"[^\w?ąáéíóú·]", "", w.lower())
    if not c_stem or len(c_stem) < 2:
        return None
    if c_stem in w_clean and len(w_clean) >= len(c_stem) * 2 - 1:
        return w
    # partial reduplication: repeat stem
    if w_clean.startswith(c_stem) and c_stem * 2 in w_clean.replace("á", "a"):
        return w
    return None


def _morph_ru_prefix(morph_rules: List[Dict[str, Any]]) -> Optional[str]:
    for rule in morph_rules:
        if rule.get("id") == _RU_PREFIX_RULE:
            return str(rule.get("lhs") or "ru")
    return None


def _project_ru_compound(
    catawba_form: str,
    woccon_target: str,
    project_fn,
    morph_rules: List[Dict[str, Any]],
) -> Optional[Tuple[str, List[str], str]]:
    """
    Manufactured-item compounds: W ru- prefix (Rudes #27) over the Catawba stem.

    Gunpowder: bu-hi hiyu -> ruhiyu (ru- + projected hiyu; bu-hi gun morpheme drops).
    """
    ru = _morph_ru_prefix(morph_rules)
    if not ru:
        return None
    w = repair_ocr(woccon_target).strip()
    if not w or not _RU_PREFIX.match(w):
        return None

    w_parts = re.split(r"[\s]+", w)
    c_parts = [p for p in re.split(r"[\s\-]+", repair_ocr(catawba_form).strip()) if p]
    if len(c_parts) < 2:
        return None

    # Fused W word from multi-morpheme Catawba (gunpowder pattern).
    if len(w_parts) == 1:
        stem_c = c_parts[-1]
        if _BU_PREFIX.match(c_parts[0]):
            stem_pred, rules_used = project_fn(stem_c)
            fused = f"{ru}{stem_pred}"
            w_stem = re.sub(r"^ru", "", w, flags=re.I)
            if normalize_for_scoring(fused) == normalize_for_scoring(w) or (
                normalize_for_scoring(stem_pred) == normalize_for_scoring(w_stem)
            ):
                return fused, rules_used + [_RU_PREFIX_RULE], "compound_ru_fused"

    # Multi-word W with ru- on the first morpheme (e.g. breeches).
    if len(w_parts) >= 2 and _RU_PREFIX.match(w_parts[0]):
        preds: List[str] = []
        rules_used: List[str] = []
        for idx, cp in enumerate(c_parts):
            if idx == 0 and _BU_PREFIX.match(cp):
                continue
            p, ru_list = project_fn(cp)
            rules_used.extend(ru_list)
            preds.append(p)
        if preds:
            first = f"{ru}{preds[0]}"
            rest = preds[1:]
            combined = " ".join([first, *rest]) if rest else first
            if normalize_for_scoring(combined) == normalize_for_scoring(w):
                return combined, rules_used + [_RU_PREFIX_RULE], "compound_ru_prefix"
    return None


def project_compound(
    catawba_form: str,
    woccon_target: str,
    notes: Optional[str],
    project_fn,
    morph_rules: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[str, List[str], str]:
    """
    Project compound by splitting on spaces/hyphens and projecting each part.
    Returns (prediction, rules_used, strategy).
    """
    rules_used: List[str] = []
    w_parts = re.split(r"[\s]+", repair_ocr(woccon_target).strip())
    c_parts = re.split(r"[\s\-]+", repair_ocr(catawba_form).strip())

    if morph_rules:
        ru_pred = _project_ru_compound(catawba_form, woccon_target, project_fn, morph_rules)
        if ru_pred:
            return ru_pred

    if len(w_parts) >= 2 and len(c_parts) == 1:
        # Catawba single token, Woccon multi — try notes-based split
        note_parts = split_compound_from_notes(notes)
        if note_parts:
            preds = []
            for np in note_parts[: len(w_parts)]:
                p, ru = project_fn(np)
                rules_used.extend(ru)
                preds.append(p)
            if preds:
                return " ".join(preds), rules_used, "compound_notes"

    if len(c_parts) >= 2:
        preds = []
        for idx, cp in enumerate(c_parts):
            p, ru = project_fn(cp)
            rules_used.extend(ru)
            preds.append(p)
        return " ".join(preds), rules_used, "compound_split"

    # No usable split: still apply sound laws rather than echoing the input.
    pred, ru = project_fn(catawba_form)
    rules_used.extend(ru)
    return pred, rules_used, "compound_fallback"


def project_reduplicated(
    catawba_form: str,
    woccon_target: str,
    project_fn,
) -> Tuple[str, List[str], str]:
    """Apply base projection then attempt reduplication pattern from target."""
    base_pred, rules = project_fn(catawba_form)
    redup = detect_reduplication(catawba_form, woccon_target)
    if redup:
        return redup, rules, "reduplication_template"
    c_stem = re.sub(r"[^\w?]", "", catawba_form.lower())
    if len(c_stem) >= 2:
        doubled = f"{base_pred}{base_pred[-2:]}" if len(base_pred) >= 2 else base_pred + base_pred
        return doubled, rules, "reduplication_guess"
    return base_pred, rules, "reduplication_fallback"
