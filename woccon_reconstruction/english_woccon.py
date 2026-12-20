"""Load the community English-Woccon teaching lexicon for holdout targets."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_ENGLISH_WOCCON = ROOT / "woccon_language/drive_staging/English-Woccon.json"
FALLBACK_ENGLISH_WOCCON = ROOT / "woccon_language/drive_staging_local/English-Woccon.json"


def norm_gloss(s: Optional[str]) -> str:
    """Normalize an English gloss for lookup."""
    if not s:
        return ""
    text = s.lower()
    text = re.sub(r"\[.*?\]", "", text)  # drop bracketed citations
    text = re.sub(r"[^a-z0-9 /]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def norm_woccon(s: Optional[str]) -> str:
    if not s:
        return ""
    return re.sub(r"[^a-z]", "", s.lower())


def norm_pronunciation(s: Optional[str]) -> str:
    """Fold community pronunciation guides to a comparable ASCII string."""
    if not s:
        return ""
    text = s.lower()
    text = re.sub(r"\[.*?\]", "", text)
    text = re.sub(r"[^a-z]", "", text)
    return text


def resolve_english_woccon_path(path: Optional[Path] = None) -> Path:
    if path and path.is_file():
        return path
    if DEFAULT_ENGLISH_WOCCON.is_file():
        return DEFAULT_ENGLISH_WOCCON
    if FALLBACK_ENGLISH_WOCCON.is_file():
        return FALLBACK_ENGLISH_WOCCON
    raise FileNotFoundError(
        "English-Woccon staging not found; expected "
        f"{DEFAULT_ENGLISH_WOCCON} or {FALLBACK_ENGLISH_WOCCON}"
    )


def load_english_woccon(path: Optional[Path] = None) -> List[Dict[str, Any]]:
    src = resolve_english_woccon_path(path)
    data = json.loads(src.read_text(encoding="utf-8"))
    return list(data.get("lexicon_entries") or [])


def build_gloss_index(entries: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """Map normalized gloss -> one or more English-Woccon rows."""
    index: Dict[str, List[Dict[str, Any]]] = {}
    for entry in entries:
        raw = entry.get("english") or ""
        key = norm_gloss(raw)
        if not key:
            continue
        index.setdefault(key, []).append(entry)
        # Also index the first segment before a slash: "All/That's all" -> "all"
        if "/" in raw:
            first = norm_gloss(raw.split("/", 1)[0])
            if first and first != key:
                index.setdefault(first, []).append(entry)
    return index


def lookup_by_gloss(
    gloss: Optional[str],
    index: Dict[str, List[Dict[str, Any]]],
    *,
    lawson_hint: Optional[str] = None,
) -> Tuple[Optional[Dict[str, Any]], str]:
    """
    Find the best English-Woccon row for a cognate gloss.

    Returns (entry, match_kind) where match_kind is exact_gloss, slash_head,
    lawson_norm, or none.
    """
    key = norm_gloss(gloss)
    if not key:
        return None, "none"

    hits = index.get(key)
    if hits:
        if len(hits) == 1:
            return hits[0], "exact_gloss"
        if lawson_hint:
            law = norm_woccon(lawson_hint)
            for row in hits:
                if norm_woccon(row.get("woccon")) == law:
                    return row, "exact_gloss+lawson"
        return hits[0], "exact_gloss"

    # Token overlap fallback for multi-word glosses ("come along" vs "come")
    tokens = [t for t in key.split() if len(t) > 2]
    if tokens:
        best: Optional[Dict[str, Any]] = None
        best_score = 0
        for candidate_key, rows in index.items():
            c_tokens = set(candidate_key.split())
            score = sum(1 for t in tokens if t in c_tokens)
            if score > best_score:
                best_score = score
                best = rows[0]
        if best and best_score >= max(1, len(tokens) - 1):
            return best, "token_overlap"

    if lawson_hint:
        law = norm_woccon(lawson_hint)
        for rows in index.values():
            for row in rows:
                if norm_woccon(row.get("woccon")) == law:
                    return row, "lawson_norm"

    return None, "none"


def build_dictionary_gloss_index(entries: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """Map normalized English gloss -> Lawson dictionary rows."""
    index: Dict[str, List[Dict[str, Any]]] = {}
    for entry in entries:
        raw = entry.get("english") or ""
        key = norm_gloss(raw)
        if not key:
            continue
        index.setdefault(key, []).append(entry)
        if "/" in raw:
            first = norm_gloss(raw.split("/", 1)[0])
            if first and first != key:
                index.setdefault(first, []).append(entry)
    return index


def resolve_attested_form(
    gloss: Optional[str],
    ew_index: Dict[str, List[Dict[str, Any]]],
    dict_index: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    *,
    lawson_hint: Optional[str] = None,
) -> Tuple[Optional[str], bool, str]:
    """
    Resolve a community or Lawson attested Woccon form for a holdout gloss.

    Returns (attested_form, available, match_kind).
    """
    entry, kind = lookup_by_gloss(gloss, ew_index, lawson_hint=lawson_hint)
    if entry:
        form = (entry.get("woccon") or "").strip() or None
        if form:
            return form, True, kind

    if dict_index is not None:
        entry, kind = lookup_by_gloss(gloss, dict_index, lawson_hint=lawson_hint)
        if entry:
            form = (entry.get("woccon") or "").strip() or None
            if form:
                return form, True, f"lawson_dict:{kind}"

    return None, False, "none"


def enrich_pool_item(
    row: Dict[str, Any],
    index: Dict[str, List[Dict[str, Any]]],
) -> Dict[str, Any]:
    """Attach English-Woccon target fields to a holdout pool row."""
    lawson = row.get("lawson_form") or row.get("lawson_attested")
    gloss = row.get("gloss") or row.get("lawson_gloss")
    match, kind = lookup_by_gloss(gloss, index, lawson_hint=lawson)
    out = dict(row)
    if match:
        out["english_woccon_target"] = (match.get("woccon") or "").strip() or None
        out["english_woccon_pronunciation"] = (match.get("pronunciation") or "").strip() or None
        out["english_woccon_english"] = (match.get("english") or "").strip() or None
        out["english_woccon_match"] = kind
    else:
        out["english_woccon_target"] = row.get("lawson_attested") or row.get("lawson_form")
        out["english_woccon_pronunciation"] = None
        out["english_woccon_english"] = None
        out["english_woccon_match"] = "fallback_lawson"
    out["target_phonetic"] = row.get("woccon_reconstituted")
    return out
