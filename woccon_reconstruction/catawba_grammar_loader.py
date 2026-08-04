"""Read approved Catawba comparative grammar sidecars (linker-facing, no panel deps)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

GRAMMAR_DIR = Path("woccon_language/catawba_grammar")


def _load(name: str) -> List[Dict[str, Any]]:
    path = GRAMMAR_DIR / name
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return list(data.get("items") or [])


def load_morphemes() -> List[Dict[str, Any]]:
    return _load("morphemes.json")


def load_compounds() -> List[Dict[str, Any]]:
    return _load("compounds.json")


def load_senses() -> List[Dict[str, Any]]:
    return _load("senses.json")


def senses_for_gloss(gloss: str, *, pos: Optional[str] = None) -> List[Dict[str, Any]]:
    from woccon_reconstruction.english_woccon import norm_gloss
    from woccon_reconstruction.catawba_pos import normalize_pos

    key = norm_gloss(gloss)
    rows = []
    for row in load_senses():
        if norm_gloss(row.get("english")) != key:
            continue
        if pos and normalize_pos(row.get("pos")) != normalize_pos(pos):
            continue
        rows.append(row)
    return rows


def compound_components(form: Optional[str]) -> Optional[List[Dict[str, Any]]]:
    if not form:
        return None
    folded = form.lower().replace("·", "").replace("-", "")
    for row in load_compounds():
        surface = (row.get("surface_form") or "").lower().replace("·", "").replace("-", "")
        if surface and (surface == folded or folded.startswith(surface) or surface.startswith(folded)):
            return row.get("components")
    return None
