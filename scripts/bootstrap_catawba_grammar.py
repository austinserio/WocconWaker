#!/usr/bin/env python3
"""Bootstrap Catawba comparative grammar sidecars from staging + seed (no LLM)."""
from __future__ import annotations

import json
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from woccon_reconstruction.catawba_pos import POSSESSIVE_PREFIXES, normalize_pos  # noqa: E402
from woccon_reconstruction.comparative_utils import DEFAULT_COGNATES, load_cognate_sets  # noqa: E402
from woccon_reconstruction.english_woccon import norm_gloss  # noqa: E402
from woccon_reconstruction.morphology import split_compound_from_notes  # noqa: E402

STAGING = ROOT / "woccon_language/catawba_staging"
GRAMMAR = ROOT / "woccon_language/catawba_grammar"


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def harvest_affixes() -> list[dict]:
    rows: list[dict] = []
    seen: set[str] = set()
    for path in sorted(STAGING.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        source_path = data.get("source_path") or path.stem
        for entry in data.get("catawba_entries") or []:
            pos = (entry.get("pos") or "").lower()
            if pos not in ("prefix", "suffix"):
                continue
            form = (entry.get("catawba") or "").strip()
            if not form or form in seen:
                continue
            seen.add(form)
            rows.append(
                {
                    "id": str(uuid.uuid4()),
                    "form": form,
                    "type": pos,
                    "function": entry.get("english") or "",
                    "gloss": entry.get("english"),
                    "confidence": "scholar_stated",
                    "source_path": source_path,
                    "source_excerpt": (entry.get("source_excerpt") or "")[:500],
                    "status": "approved",
                    "approved_at": _now(),
                }
            )
    return rows


def harvest_heuristic_possessives() -> list[dict]:
    rows: list[dict] = []
    for prefix, label in POSSESSIVE_PREFIXES:
        rows.append(
            {
                "id": str(uuid.uuid4()),
                "form": prefix,
                "type": "prefix",
                "function": label,
                "confidence": "heuristic",
                "source_path": "form_match_check",
                "source_excerpt": f"Bootstrap possessive heuristic: {prefix}- = {label}",
                "status": "approved",
                "approved_at": _now(),
            }
        )
    return rows


def harvest_compounds_from_seed() -> list[dict]:
    rows: list[dict] = []
    for row in load_cognate_sets(DEFAULT_COGNATES):
        notes = row.get("notes") or ""
        parts = split_compound_from_notes(notes)
        if len(parts) < 2:
            continue
        surface = row.get("catawba_form") or row.get("woccon_reconstituted") or ""
        if not surface:
            continue
        rows.append(
            {
                "id": str(uuid.uuid4()),
                "surface_form": surface,
                "gloss": row.get("gloss") or row.get("lawson_gloss"),
                "components": [{"form": p, "gloss": None} for p in parts],
                "confidence": "scholar_stated",
                "source_path": "rudes_carter_seed",
                "source_excerpt": notes[:500],
                "status": "approved",
                "approved_at": _now(),
            }
        )
    # Known ye+hu wind compound from Resurrecting notes in methodology
    rows.append(
        {
            "id": str(uuid.uuid4()),
            "surface_form": "yéhu",
            "gloss": "wind",
            "components": [{"form": "ye", "gloss": "air"}, {"form": "hu", "gloss": "come"}],
            "confidence": "scholar_stated",
            "source_path": "Resurrecting Coastal Catawban",
            "source_excerpt": "yéhu· derived from ye (air) and hu· (come)",
            "status": "approved",
            "approved_at": _now(),
        }
    )
    return rows


def harvest_senses() -> list[dict]:
    """Unique (english, pos, catawba) tuples from staging for homograph split."""
    seen: set[tuple[str, str, str]] = set()
    rows: list[dict] = []
    for path in sorted(STAGING.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        source_path = data.get("source_path") or path.stem
        for entry in data.get("catawba_entries") or []:
            english = (entry.get("english") or "").strip()
            catawba = (entry.get("catawba") or "").strip()
            pos = normalize_pos(entry.get("pos"))
            if not english or not catawba or not pos:
                continue
            key = (norm_gloss(english), pos, catawba.lower())
            if key in seen:
                continue
            seen.add(key)
            sense_id = f"{key[0]}:{pos}:{re.sub(r'[^a-z0-9]+', '', key[2])[:12]}"
            rows.append(
                {
                    "id": str(uuid.uuid4()),
                    "sense_id": sense_id,
                    "english": english,
                    "pos": pos,
                    "catawba_form": catawba,
                    "confidence": "heuristic",
                    "source_path": source_path,
                    "status": "approved",
                    "approved_at": _now(),
                }
            )
    return rows


def write_sidecar(name: str, items: list[dict]) -> None:
    GRAMMAR.mkdir(parents=True, exist_ok=True)
    path = GRAMMAR / name
    envelope = {
        "content_language": "catawba",
        "version": 1,
        "description": "Comparative evidence only — not Woccon teaching rules.",
        "updated_at": _now(),
        "items": items,
    }
    path.write_text(json.dumps(envelope, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {path} ({len(items)} items)")


def main() -> int:
    morphemes = harvest_heuristic_possessives() + harvest_affixes()
    compounds = harvest_compounds_from_seed()
    senses = harvest_senses()
    write_sidecar("morphemes.json", morphemes)
    write_sidecar("compounds.json", compounds)
    write_sidecar("senses.json", senses)
    print(f"Bootstrap complete: {len(morphemes)} morphemes, {len(compounds)} compounds, {len(senses)} senses")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
