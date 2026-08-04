"""Panel API for Catawba comparative grammar draft review."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from panel_api.services.catawba_grammar_store import (
    append_approved_item,
    list_pending_items,
    load_approved_compounds,
    load_approved_morphemes,
    load_approved_senses,
    update_pending_status,
)


def list_drafts(*, status: str = "pending") -> List[Dict[str, Any]]:
    return list_pending_items(status=status)


def grammar_stats() -> Dict[str, int]:
    return {
        "pending": len(list_pending_items(status="pending")),
        "approved_morphemes": len(load_approved_morphemes()),
        "approved_compounds": len(load_approved_compounds()),
        "approved_senses": len(load_approved_senses()),
    }


def decide_draft(
    draft_id: str,
    decision: str,
    *,
    reviewer_note: Optional[str] = None,
    payload: Optional[dict] = None,
) -> Dict[str, Any]:
    if decision not in ("approved", "rejected"):
        raise ValueError(f"Invalid decision: {decision}")
    row = update_pending_status(draft_id, decision, reviewer_note=reviewer_note)
    if decision == "approved":
        draft_type = row.get("draft_type")
        body = {**(row.get("payload") or {}), **(payload or {})}
        append_approved_item(draft_type, body)
    return row
