"""Apply comparative-link panel decisions to the cognate seed."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_DECISIONS = Path("data/catawba_link_decisions.json")
DEFAULT_SEED = Path("woccon_language/cognate_sets/rudes_carter_seed.json")


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (s or "").lower()).strip("_")


def append_note(row: Dict[str, Any], note: str) -> None:
    existing = (row.get("notes") or "").strip()
    row["notes"] = f"{existing}; {note}".strip("; ") if existing else note


def _apply_one_item(
    item: Dict[str, Any],
    *,
    by_id: Dict[str, Dict[str, Any]],
    sets: List[Dict[str, Any]],
    existing_ids: set[str],
    existing_glosses: set[str],
    stats: Dict[str, int],
) -> None:
    decision = item.get("decision")
    if decision not in ("approved", "alias"):
        stats["skipped"] += 1
        return

    seed_id = item.get("seed_id")
    staging = (item.get("staging_catawba") or "").strip() or None
    gloss = (item.get("gloss") or "").strip()
    woccon = (item.get("woccon") or "").strip() or None
    source = item.get("source") or "panel review"

    if seed_id and seed_id in by_id:
        row = by_id[seed_id]
        if decision == "alias" and item.get("aliases"):
            aliases = row.setdefault("catawba_aliases", [])
            known = {a.get("form") for a in aliases if isinstance(a, dict)}
            for alias in item["aliases"]:
                form = alias.get("form")
                if form and form not in known and form != row.get("catawba_form"):
                    aliases.append(
                        {
                            "form": form,
                            "source": alias.get("source") or source,
                            "role": alias.get("role") or "alias",
                        }
                    )
                    stats["aliases_added"] += 1
            append_note(row, f"Alias decision applied ({gloss})")
            return

        if staging and staging != row.get("catawba_form"):
            primary = (row.get("catawba_form") or "").strip() or None
            if primary:
                # Scholar crosscheck: keep Rudes primary; staging is independent attestation.
                aliases = row.setdefault("catawba_aliases", [])
                known = {a.get("form") for a in aliases if isinstance(a, dict)}
                if staging not in known:
                    aliases.append(
                        {
                            "form": staging,
                            "source": source,
                            "role": "attested_staging",
                        }
                    )
                    stats["aliases_added"] += 1
                append_note(
                    row,
                    f"Panel approved staging alias {staging!r} from {source} (primary unchanged)",
                )
            else:
                row["catawba_form"] = staging
                stats["updated_catawba"] += 1
                append_note(row, f"Panel approved Catawba {staging!r} from {source}")
        elif staging:
            append_note(row, f"Panel confirmed Catawba ({gloss})")
        return

    if not seed_id and decision == "approved" and gloss and woccon and staging:
        gloss_key = gloss.lower()
        if gloss_key in existing_glosses:
            stats["skipped"] += 1
            return
        new_id = f"ew_link_{slug(gloss)}"
        n = 2
        while new_id in existing_ids:
            new_id = f"ew_link_{slug(gloss)}_{n}"
            n += 1
        new_row = {
            "id": new_id,
            "gloss": gloss.lower(),
            "lawson_form": woccon,
            "lawson_form_corrected": None,
            "lawson_gloss": gloss,
            "woccon_reconstituted": woccon,
            "catawba_form": staging,
            "catawba_dialect": None,
            "proto_siouan": None,
            "evidence_tier": "partial",
            "rudes_appendix": None,
            "rudes_item": None,
            "carter_set_ids": [],
            "notes": f"Community English-Woccon link; panel approved {staging!r} from {source}",
            "citation_short": "English-Woccon + panel comparative review",
            "source_path": "English-Woccon",
        }
        sets.append(new_row)
        by_id[new_id] = new_row
        existing_ids.add(new_id)
        existing_glosses.add(gloss_key)
        stats["new_rows"] += 1


def _empty_stats() -> Dict[str, int]:
    return {
        "updated_catawba": 0,
        "aliases_added": 0,
        "new_rows": 0,
        "skipped": 0,
    }


def _load_seed(seed_path: Path) -> tuple[Dict[str, Any], List[Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    envelope = json.loads(seed_path.read_text(encoding="utf-8"))
    sets: List[Dict[str, Any]] = envelope.get("sets") or []
    by_id = {r["id"]: r for r in sets}
    return envelope, sets, by_id


def _write_seed(envelope: Dict[str, Any], sets: List[Dict[str, Any]], seed_path: Path) -> None:
    envelope["sets"] = sets
    envelope["panel_decisions_applied_at"] = (
        datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    )
    seed_path.write_text(
        json.dumps(envelope, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def apply_decisions(
    decisions_path: Path,
    seed_path: Path,
    *,
    dry_run: bool = False,
    only_items: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, int]:
    decisions = json.loads(decisions_path.read_text(encoding="utf-8"))
    envelope, sets, by_id = _load_seed(seed_path)
    existing_ids = set(by_id)
    existing_glosses = {(r.get("gloss") or "").lower() for r in sets}
    stats = _empty_stats()

    items = only_items if only_items is not None else (decisions.get("items") or [])
    for item in items:
        _apply_one_item(
            item,
            by_id=by_id,
            sets=sets,
            existing_ids=existing_ids,
            existing_glosses=existing_glosses,
            stats=stats,
        )

    if not dry_run and any(stats[k] for k in ("updated_catawba", "aliases_added", "new_rows")):
        _write_seed(envelope, sets, seed_path)

    return stats


def apply_decision_record(
    record: Dict[str, Any],
    seed_path: Path = DEFAULT_SEED,
    *,
    dry_run: bool = False,
) -> Dict[str, int]:
    """Apply a single panel decision record to the cognate seed."""
    envelope, sets, by_id = _load_seed(seed_path)
    existing_ids = set(by_id)
    existing_glosses = {(r.get("gloss") or "").lower() for r in sets}
    stats = _empty_stats()
    _apply_one_item(
        record,
        by_id=by_id,
        sets=sets,
        existing_ids=existing_ids,
        existing_glosses=existing_glosses,
        stats=stats,
    )
    if not dry_run and any(stats[k] for k in ("updated_catawba", "aliases_added", "new_rows")):
        _write_seed(envelope, sets, seed_path)
    return stats


def seed_pool_stats(seed_path: Path = DEFAULT_SEED) -> Dict[str, Any]:
    if not seed_path.is_file():
        return {"seed_pool_size": 0, "panel_decisions_applied_at": None}
    envelope = json.loads(seed_path.read_text(encoding="utf-8"))
    sets = envelope.get("sets") or []
    return {
        "seed_pool_size": len(sets),
        "panel_decisions_applied_at": envelope.get("panel_decisions_applied_at"),
    }
