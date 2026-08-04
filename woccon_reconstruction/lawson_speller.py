"""Thin Latin display formatter for Tier-2 reconstructed Woccon forms.

This is NOT a Lawson orthography recovery system. Lawson explorer spellings
(`cose` for `kus`) are underdetermined from phonetics at current data size.
Use this only when Lawson/community never wrote the word and a teachable Latin
surface is needed for display.

Tier 1 attested words should use the exact English-Woccon spelling instead.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, Optional

# Lawson-era digraph habits observed in English-Woccon (frequency-based hints only).
_COMMON_DIGRAPHS = ("au", "oo", "ee", "ch", "sh", "ou")

_GLOTTAL = {"?", "ʔ", "ʼ", "ʻ"}
_LENGTH = {"·", "⋅", "•"}


def _fold_vowels(s: str) -> str:
    """Fold accented vowels to ASCII for Lawson-style Latin output."""
    folds = str.maketrans(
        "áéíóúàèìòùâêîôûäëïöü",
        "aeiouaeiouaeiouaeiou",
    )
    s = s.translate(folds)
    return (
        s.replace("ą", "a")
        .replace("ę", "e")
        .replace("į", "i")
        .replace("ų", "u")
    )


def strip_phonetic_markers(s: Optional[str]) -> str:
    """Remove phonetic-only notation; keep Lawson-legal Latin letters."""
    if not s:
        return ""
    text = s.strip()
    for ch in _GLOTTAL | _LENGTH:
        text = text.replace(ch, "")
    text = _fold_vowels(text)
    text = unicodedata.normalize("NFC", text)
    # Lawson used mostly a-z; keep hyphen for compounds.
    text = re.sub(r"[^a-zA-Z\- ]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text.lower()


def resolve_display_form(
    phonetic: Optional[str],
    *,
    lawson_attested: Optional[str] = None,
    phonetic_target: Optional[str] = None,
    phonetic_exact: bool = False,
) -> Dict[str, Any]:
    """
    Choose teachable Lawson display: attested spelling when phonetics match, else strip.
    """
    if phonetic_exact and lawson_attested and (lawson_attested or "").strip():
        return {
            "display": lawson_attested.strip(),
            "provenance_status": "attested",
            "strategy": "tier1_lawson",
            "source_phonetic": (phonetic or "").strip(),
        }
    return format_for_display(phonetic)


def format_for_display(phonetic: Optional[str]) -> Dict[str, Any]:
    """
    Produce a teachable Latin surface from a Rudes-style phonetic form.

    Returns dict with `display`, `provenance_status`, and `strategy`.
    """
    if not phonetic or not phonetic.strip():
        return {
            "display": "",
            "provenance_status": "unknown",
            "strategy": "empty",
        }
    base = strip_phonetic_markers(phonetic)
    if not base:
        return {
            "display": "",
            "provenance_status": "reconstructed",
            "strategy": "stripped_empty",
        }
    # Collapse internal spaces for single-word display; preserve hyphens.
    parts = [p for p in re.split(r"[\s\-]+", base) if p]
    if len(parts) > 1:
        display = "-".join(parts)
        strategy = "compound_join"
    else:
        display = parts[0] if parts else base.replace(" ", "")
        strategy = "simple_strip"
    return {
        "display": display,
        "provenance_status": "reconstructed",
        "strategy": strategy,
        "source_phonetic": phonetic.strip(),
    }


def conforms_to_lawson_alphabet(display: str) -> bool:
    """Check display uses only Lawson-era Latin (no phonetic diacritics)."""
    if not display:
        return False
    return bool(re.fullmatch(r"[a-zA-Z\-]+", display))
