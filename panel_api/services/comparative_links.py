"""Load and persist Catawba cognate link review queue + human decisions."""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from panel_api.services.apply_link_decisions import (
    apply_decision_record,
    seed_pool_stats,
)
from panel_api.services.form_match_check import build_same_word_check, same_word_stats

REVIEW_QUEUE_PATH = Path("data/catawba_link_review_queue.json")
DECISIONS_PATH = Path("data/catawba_link_decisions.json")

DECISION_RESOLVED = frozenset({"approved", "rejected", "alias"})
VALID_DECISIONS = frozenset({"approved", "rejected", "alias", "unsure"})


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _fold(s: Optional[str]) -> str:
    if not s:
        return ""
    text = unicodedata.normalize("NFD", s)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def _gloss(item: Dict[str, Any]) -> str:
    raw = item.get("gloss") or item.get("english_gloss") or item.get("english") or ""
    return raw.rstrip("=").strip()


def _short_source(path: Optional[str]) -> str:
    if not path:
        return ""
    name = path.replace("Catawba Language_", "").replace(".pdf", "")
    return name.split("_")[0] if "_" in name else name


def item_key(item: Dict[str, Any], item_type: str) -> str:
    seed_id = item.get("seed_id")
    if seed_id:
        return str(seed_id)
    gloss = _fold(_gloss(item))
    candidate = _fold(item.get("catawba_candidate") or item.get("staging_catawba") or "")
    return f"{item_type}:{gloss}:{candidate}" if candidate else f"{item_type}:{gloss}"


def _dedupe_crosscheck(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen: set[str] = set()
    out: List[Dict[str, Any]] = []
    for item in items:
        key = item.get("seed_id") or f"{item.get('english')}|{item.get('catawba_candidate')}"
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def load_decisions() -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]:
    if not DECISIONS_PATH.is_file():
        return {"version": 1, "items": []}, {}
    try:
        data = json.loads(DECISIONS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"version": 1, "items": []}, {}
    by_key: Dict[str, Dict[str, Any]] = {}
    for item in data.get("items") or []:
        key = item.get("seed_id") or _fold(item.get("gloss") or "")
        if key:
            by_key[key] = item
        # Also index by gloss for legacy lookups
        gloss_key = _fold(item.get("gloss") or "")
        if gloss_key and gloss_key not in by_key:
            by_key[gloss_key] = item
    return data, by_key


def lookup_decision(item: Dict[str, Any], decisions: Dict[str, Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    for key in (
        item.get("seed_id"),
        item_key(item, item.get("item_type") or ""),
        _fold(_gloss(item)),
    ):
        if key and key in decisions:
            return decisions[key]
    return None


def _normalize_item(raw: Dict[str, Any], item_type: str, decisions: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    gloss = _gloss(raw)
    woccon = raw.get("woccon") or raw.get("woccon_form") or raw.get("woccon_reconstituted")
    lawson = raw.get("lawson_form")
    rudes_catawba = raw.get("rudes_catawba") or raw.get("existing_catawba")
    staging = raw.get("staging_catawba") or raw.get("catawba_candidate")
    source = raw.get("catawba_source") or raw.get("source") or ""
    key = item_key({**raw, "item_type": item_type}, item_type)
    dec = lookup_decision({**raw, "seed_id": raw.get("seed_id"), "item_type": item_type}, decisions)
    decision = (dec or {}).get("decision")
    resolved = decision in DECISION_RESOLVED
    status = "resolved" if resolved else "open"

    normalized = {
        "item_key": key,
        "item_type": item_type,
        "gloss": gloss,
        "woccon": woccon,
        "lawson_form": lawson,
        "woccon_reconstituted": raw.get("woccon_reconstituted"),
        "rudes_catawba": rudes_catawba,
        "staging_catawba": staging,
        "source": _short_source(source) or source,
        "source_path": source or None,
        "seed_id": raw.get("seed_id"),
        "match_kind": raw.get("match_kind"),
        "form_similarity": raw.get("form_similarity"),
        "confidence": raw.get("confidence"),
        "woccon_pos": raw.get("woccon_pos"),
        "catawba_pos": raw.get("catawba_pos"),
        "pos_clash": raw.get("pos_clash"),
        "recommended_action": raw.get("recommended_action"),
        "action": raw.get("action"),
        "rudes_appendix": raw.get("rudes_appendix"),
        "evidence_tier": raw.get("evidence_tier"),
        "priority": raw.get("priority"),
        "decision": decision,
        "reviewer_note": (dec or {}).get("reviewer_note"),
        "decided_at": (dec or {}).get("decided_at"),
        "status": status,
    }
    normalized["same_word_check"] = build_same_word_check(normalized)
    return normalized


def load_queue_items() -> List[Dict[str, Any]]:
    if not REVIEW_QUEUE_PATH.is_file():
        return []
    try:
        queue = json.loads(REVIEW_QUEUE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []

    _, decisions = load_decisions()
    items: List[Dict[str, Any]] = []

    for raw in queue.get("seed_gap_queue") or []:
        items.append(_normalize_item(raw, "seed_gap", decisions))

    for raw in queue.get("new_cognate_candidates") or []:
        items.append(_normalize_item(raw, "new_cognate", decisions))

    cross = queue.get("scholar_crosscheck_queue") or []
    for raw in _dedupe_crosscheck([r for r in cross if r.get("confidence") == "certain"]):
        items.append(_normalize_item(raw, "crosscheck", decisions))

    conflicts = [
        r
        for r in cross
        if r.get("confidence") != "certain" and "scholar_conflict" in (r.get("match_kind") or "")
    ]
    for raw in _dedupe_crosscheck(conflicts):
        items.append(_normalize_item(raw, "scholar_conflict", decisions))

    items.sort(key=lambda r: (r.get("priority") or 99, -(r.get("form_similarity") or 0), r.get("gloss") or ""))
    return items


def load_stats() -> Dict[str, Any]:
    items = load_queue_items()
    by_type: Dict[str, Dict[str, int]] = {}
    for item in items:
        t = item["item_type"]
        bucket = by_type.setdefault(t, {"total": 0, "open": 0, "resolved": 0})
        bucket["total"] += 1
        if item["status"] == "open":
            bucket["open"] += 1
        else:
            bucket["resolved"] += 1

    queue_meta: Dict[str, Any] = {}
    if REVIEW_QUEUE_PATH.is_file():
        try:
            queue = json.loads(REVIEW_QUEUE_PATH.read_text(encoding="utf-8"))
            queue_meta = {
                "generated_at": queue.get("generated_at"),
                "instructions": queue.get("instructions"),
                "queue_path": str(REVIEW_QUEUE_PATH),
            }
        except (OSError, json.JSONDecodeError):
            pass

    same_word = same_word_stats(items)
    instructions = queue_meta.get("instructions") or ""
    verify_note = (
        "Before approving, confirm each link is the same word—not just the same English gloss. "
        "Check the Same word? panel: green = likely cognate, amber = verify, red = gloss collision risk."
    )
    if verify_note not in instructions:
        instructions = f"{instructions} {verify_note}".strip() if instructions else verify_note

    return {
        **queue_meta,
        "instructions": instructions,
        "total": len(items),
        "open": sum(1 for i in items if i["status"] == "open"),
        "resolved": sum(1 for i in items if i["status"] == "resolved"),
        "by_type": by_type,
        "same_word": same_word,
        **seed_pool_stats(),
    }


def find_item_by_key(item_key_str: str) -> Optional[Dict[str, Any]]:
    for item in load_queue_items():
        if item["item_key"] == item_key_str:
            return item
    return None


def save_decision(
    item_key_str: str,
    decision: str,
    reviewer_note: Optional[str] = None,
    same_word_confirmed: bool = False,
) -> Dict[str, Any]:
    if decision not in VALID_DECISIONS:
        raise ValueError(f"Invalid decision: {decision}")

    item = find_item_by_key(item_key_str)
    if not item:
        raise KeyError(item_key_str)

    check = item.get("same_word_check") or {}
    needs_confirm = check.get("same_word_confidence") in ("risky", "low")
    if decision in ("approved", "alias") and needs_confirm and not same_word_confirmed:
        raise ValueError(
            "Confirm Same word? before approving — this link may be an English gloss collision."
        )

    data, _ = load_decisions()
    items: List[Dict[str, Any]] = list(data.get("items") or [])

    record = {
        "seed_id": item.get("seed_id"),
        "gloss": item.get("gloss"),
        "woccon": item.get("woccon"),
        "rudes_catawba": item.get("rudes_catawba"),
        "staging_catawba": item.get("staging_catawba"),
        "source": item.get("source"),
        "decision": decision,
        "decided_at": _now_iso(),
    }
    if reviewer_note:
        record["reviewer_note"] = reviewer_note.strip()

    lookup_keys = {item_key_str}
    if item.get("seed_id"):
        lookup_keys.add(item["seed_id"])
    lookup_keys.add(_fold(item.get("gloss") or ""))

    updated = False
    for i, existing in enumerate(items):
        existing_keys = {existing.get("seed_id"), _fold(existing.get("gloss") or "")}
        existing_keys.discard(None)
        existing_keys.discard("")
        if existing_keys & lookup_keys:
            merged = {**existing, **record}
            items[i] = merged
            updated = True
            record = merged
            break

    if not updated:
        items.append(record)

    data["items"] = items
    data["updated_at"] = _now_iso()
    if "version" not in data:
        data["version"] = 1

    DECISIONS_PATH.parent.mkdir(parents=True, exist_ok=True)
    DECISIONS_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    seed_apply: Optional[Dict[str, int]] = None
    if decision in ("approved", "alias"):
        seed_apply = apply_decision_record(record)

    result = {
        **item,
        **record,
        "item_key": item_key_str,
        "status": "resolved" if decision in DECISION_RESOLVED else "open",
    }
    if seed_apply is not None:
        result["seed_apply"] = seed_apply
        result["seed_pool_size"] = seed_pool_stats()["seed_pool_size"]
    return result
