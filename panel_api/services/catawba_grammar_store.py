"""File-backed Catawba comparative grammar inventory (morphemes, compounds, senses)."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _repo_path(raw: str | Path) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else _REPO_ROOT / p


GRAMMAR_DIR = _repo_path("woccon_language/catawba_grammar")
MORPHEMES_PATH = GRAMMAR_DIR / "morphemes.json"
COMPOUNDS_PATH = GRAMMAR_DIR / "compounds.json"
SENSES_PATH = GRAMMAR_DIR / "senses.json"
PENDING_PATH = _repo_path("data/catawba_grammar_pending.json")

VALID_DRAFT_TYPES = frozenset({"morpheme", "compound", "sense"})
VALID_STATUSES = frozenset({"pending", "approved", "rejected"})


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _read_envelope(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {"content_language": "catawba", "version": 1, "items": []}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"content_language": "catawba", "version": 1, "items": []}


def _write_envelope(path: Path, envelope: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    envelope["updated_at"] = _now_iso()
    path.write_text(json.dumps(envelope, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def load_approved_morphemes() -> List[Dict[str, Any]]:
    return list(_read_envelope(MORPHEMES_PATH).get("items") or [])


def load_approved_compounds() -> List[Dict[str, Any]]:
    return list(_read_envelope(COMPOUNDS_PATH).get("items") or [])


def load_approved_senses() -> List[Dict[str, Any]]:
    return list(_read_envelope(SENSES_PATH).get("items") or [])


def load_pending() -> Dict[str, Any]:
    if not PENDING_PATH.is_file():
        return {"version": 1, "content_language": "catawba", "items": []}
    try:
        return json.loads(PENDING_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"version": 1, "content_language": "catawba", "items": []}


def save_pending(data: Dict[str, Any]) -> None:
    PENDING_PATH.parent.mkdir(parents=True, exist_ok=True)
    data["updated_at"] = _now_iso()
    PENDING_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def append_approved_item(draft_type: str, item: Dict[str, Any]) -> None:
    path_map = {
        "morpheme": MORPHEMES_PATH,
        "compound": COMPOUNDS_PATH,
        "sense": SENSES_PATH,
    }
    path = path_map.get(draft_type)
    if not path:
        raise ValueError(f"Unknown draft type: {draft_type}")
    envelope = _read_envelope(path)
    items = list(envelope.get("items") or [])
    item = {**item, "status": "approved", "approved_at": _now_iso()}
    items.append(item)
    envelope["items"] = items
    _write_envelope(path, envelope)


def list_pending_items(status: Optional[str] = "pending") -> List[Dict[str, Any]]:
    data = load_pending()
    items = list(data.get("items") or [])
    if status:
        items = [i for i in items if i.get("status") == status]
    return items


def add_pending_draft(draft: Dict[str, Any]) -> Dict[str, Any]:
    data = load_pending()
    items = list(data.get("items") or [])
    row = {
        "id": draft.get("id") or str(uuid.uuid4()),
        "draft_type": draft["draft_type"],
        "status": "pending",
        "confidence": draft.get("confidence", "llm_inferred"),
        "source_path": draft.get("source_path"),
        "source_excerpt": draft.get("source_excerpt"),
        "payload": draft.get("payload") or {},
        "created_at": _now_iso(),
    }
    items.append(row)
    data["items"] = items
    save_pending(data)
    return row


def update_pending_status(draft_id: str, status: str, *, reviewer_note: Optional[str] = None) -> Dict[str, Any]:
    if status not in VALID_STATUSES:
        raise ValueError(f"Invalid status: {status}")
    data = load_pending()
    items = list(data.get("items") or [])
    found: Optional[Dict[str, Any]] = None
    for i, item in enumerate(items):
        if item.get("id") == draft_id:
            item = {**item, "status": status, "decided_at": _now_iso()}
            if reviewer_note:
                item["reviewer_note"] = reviewer_note.strip()
            items[i] = item
            found = item
            break
    if not found:
        raise KeyError(draft_id)
    data["items"] = items
    save_pending(data)
    return found


def possessive_prefixes_from_inventory() -> List[tuple[str, str]]:
    """Merge heuristic possessives with approved morpheme inventory."""
    from woccon_reconstruction.catawba_pos import POSSESSIVE_PREFIXES

    out: List[tuple[str, str]] = list(POSSESSIVE_PREFIXES)
    seen = {p for p, _ in out}
    for row in load_approved_morphemes():
        form = (row.get("form") or row.get("morpheme") or "").strip().lstrip("-")
        if not form:
            continue
        folded = form.lower().rstrip("·")
        if row.get("type") != "prefix" and row.get("morpheme_type") != "prefix":
            continue
        label = row.get("function") or row.get("gloss") or "prefix"
        if folded and folded not in seen:
            out.append((folded, label))
            seen.add(folded)
    out.sort(key=lambda x: -len(x[0]))
    return out
