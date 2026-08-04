"""POS normalization and clash detection for Catawba comparative linking."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

# Major POS classes used for link demotion (noun vs verb).
_NOUN_LIKE = frozenset({"noun", "pronoun", "numeral", "adjective", "locative"})
_VERB_LIKE = frozenset({"verb", "adverb"})
_AFFIX_LIKE = frozenset({"prefix", "suffix", "particle"})

# Longest-first possessive / person prefixes on folded Catawba forms.
POSSESSIVE_PREFIXES: List[Tuple[str, str]] = [
    ("ne", "1st person (my)"),
    ("ni", "1st person (my)"),
    ("n", "1st person (my)"),
    ("hee", "3rd person possessive (his/her)"),
    ("h", "3rd person possessive (his/her)"),
    ("wi", "1st plural / our"),
]


def normalize_pos(pos: Optional[str]) -> Optional[str]:
    """Collapse noisy extract POS tags to a comparable class."""
    if not pos:
        return None
    text = pos.strip().lower()
    if not text or text in ("unknown", "?", "n/a"):
        return None
    if "verb phrase" in text or text == "vp":
        return "verb"
    if text.startswith("verb"):
        return "verb"
    if text.startswith("noun"):
        return "noun"
    if text in ("adj", "adjective"):
        return "adjective"
    if text in ("adv", "adverb"):
        return "adverb"
    if text in ("pron", "pronoun"):
        return "pronoun"
    if text in ("num", "numeral", "number"):
        return "numeral"
    if text in ("pref", "prefix"):
        return "prefix"
    if text in ("suf", "suffix"):
        return "suffix"
    if text in ("part", "particle"):
        return "particle"
    if text in ("phrase", "sentence", "interjection", "conjunction", "determiner"):
        return text
    return text


def pos_major_class(pos: Optional[str]) -> Optional[str]:
    """Map normalized POS to noun / verb / affix / other for clash checks."""
    norm = normalize_pos(pos)
    if not norm:
        return None
    if norm in _NOUN_LIKE:
        return "noun"
    if norm in _VERB_LIKE:
        return "verb"
    if norm in _AFFIX_LIKE:
        return "affix"
    return "other"


def pos_clash(pos_a: Optional[str], pos_b: Optional[str]) -> bool:
    """True when two POS tags are incompatible for cognate linking."""
    ma, mb = pos_major_class(pos_a), pos_major_class(pos_b)
    if not ma or not mb or ma == mb:
        return False
    if {ma, mb} == {"noun", "verb"}:
        return True
    if "affix" in (ma, mb) and ma != mb:
        return True
    return False


def pick_best_catawba_hit(
    hits: List[Dict[str, Any]],
    *,
    woccon_pos: Optional[str] = None,
    existing_catawba: Optional[str] = None,
    form_similarity_fn=None,
) -> Tuple[Optional[Dict[str, Any]], str]:
    """Choose best staging row when multiple Catawba entries share a gloss."""
    if not hits:
        return None, "none"
    if len(hits) == 1:
        return hits[0], "exact_gloss"

    from woccon_reconstruction.orthography import normalize_for_scoring

    if existing_catawba:
        ex_norm = normalize_for_scoring(existing_catawba)
        for h in hits:
            if normalize_for_scoring(h["catawba"]) == ex_norm:
                return h, "exact_gloss+scholar_agree"
        # Fall through — conflict among hits
        best = hits[0]
        return best, "exact_gloss+scholar_conflict"

    ew_norm = normalize_pos(woccon_pos)
    if ew_norm:
        same_pos = [h for h in hits if normalize_pos(h.get("pos")) == ew_norm]
        if same_pos:
            return same_pos[0], "exact_gloss+pos_match"

    # Prefer noun for nominal glosses when no EW pos
    nouns = [h for h in hits if pos_major_class(h.get("pos")) == "noun"]
    if nouns and len(nouns) < len(hits):
        return nouns[0], "exact_gloss+pos_prefer_noun"

    return hits[0], "exact_gloss+pos_ambiguous"


def demote_confidence_for_pos(
    confidence: str,
    *,
    woccon_pos: Optional[str],
    catawba_pos: Optional[str],
    match_kind: str,
) -> str:
    """Demote linker confidence when POS tags clash."""
    if confidence in ("unlinked", "gloss_only"):
        return confidence
    if not pos_clash(woccon_pos, catawba_pos):
        return confidence
    if confidence == "certain":
        return "tentative"
    if confidence == "probable":
        return "tentative"
    if confidence == "tentative":
        return "gloss_only"
    return "gloss_only"
