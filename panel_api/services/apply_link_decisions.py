"""Apply panel comparative-link decisions to cognate seed JSON."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

DEFAULT_SEED_PATH = Path("woccon_language/cognate_sets/rudes_carter_seed.json")


def seed_pool_stats(seed_path: Optional[Path] = None) -> Dict[str, int]:
    path = seed_path or DEFAULT_SEED_PATH
    if not path.is_file():
        return {"seed_pool_size": 0}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {"seed_pool_size": len(data.get("sets") or [])}


def apply_decision_record(
    record: Dict[str, Any],
    *,
    seed_path: Optional[Path] = None,
) -> Dict[str, int]:
    """Write an approved/alias decision into the cognate seed file."""
    path = seed_path or DEFAULT_SEED_PATH
    stats = {"updated_catawba": 0, "aliases_added": 0, "new_rows": 0, "skipped": 0}
    if record.get("decision") not in ("approved", "alias"):
        stats["skipped"] = 1
        return stats
    if not path.is_file():
        stats["skipped"] = 1
        return stats

    envelope = json.loads(path.read_text(encoding="utf-8"))
    sets = envelope.setdefault("sets", [])
    seed_id = record.get("seed_id")
    staging = (record.get("staging_catawba") or "").strip()
    if not seed_id or not staging:
        stats["skipped"] = 1
        return stats

    row = next((s for s in sets if s.get("id") == seed_id), None)
    if not row:
        stats["skipped"] = 1
        return stats

    primary = (row.get("catawba_form") or "").strip()
    if primary:
        aliases = row.setdefault("catawba_aliases", [])
        if not any(isinstance(a, dict) and a.get("form") == staging for a in aliases):
            aliases.append({"form": staging, "source": record.get("source")})
            stats["aliases_added"] = 1
    else:
        row["catawba_form"] = staging
        stats["updated_catawba"] = 1

    path.write_text(json.dumps(envelope, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return stats
