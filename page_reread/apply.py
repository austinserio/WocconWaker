"""Apply matches to a Catawba staging JSON and the panel's PendingCatawbaLexicon rows.

Policy (Speck, Dec 2026):
* confident (``match.CONFIDENT`` without variants): form replaced, row keeps its status;
* confident + variants: form replaced, row -> pending with a note listing the variants;
* fuzzy / not_found: form kept, row -> pending with a note.
Every changed staging entry keeps its old form in ``catawba_prev`` and gets a ``verification``
record. Panel rows are resolved to ids for *all* entries before any row is changed, so two entries
that swap spellings cannot capture each other's rows (the Speck "itus / itu's" bug).
"""
from __future__ import annotations

import collections
import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .match import CONFIDENT


def decide(m: Dict) -> Tuple[str, bool, Optional[str], str]:
    """-> (new_form, queue_for_review, reviewer_note, verification_status)."""
    base = m["status"].split("+")[0]
    variants = "+variants" in m["status"]
    page = m.get("found_page")
    if base in CONFIDENT:
        if variants:
            note = (f"Page re-read (p.{page}) found this word with different marks elsewhere on the page: "
                    + " | ".join(m["variants_on_page"]) + ". Applied the most common form; check which one this entry is.")
            return m["proposed"], True, note, "variant_review"
        return m["proposed"], False, None, "verified"
    if base == "fuzzy":
        return m["stored"], True, f"Page re-read (p.{page}) found a close but different word: {m['proposed']}. Check against the page.", "needs_review_close_match"
    return m["stored"], True, "Page re-read could not find this word on its page; may be mis-extracted, a note, or split across lines.", "needs_review_not_found"


def _image_with_choices(m: Dict) -> Optional[Dict]:
    """Image location plus what a reviewer can pick from: the variants on the page (each with its
    own strip) or, for a close match, the reading the page actually has."""
    img = m.get("source_image")
    if not img:
        return None
    img = dict(img)
    if m.get("variants_on_page"):
        vi = m.get("variant_images") or {}
        img["variants"] = [{"form": v, "image": vi.get(v)} for v in m["variants_on_page"]]
    if m["status"].split("+")[0] == "fuzzy" and m.get("proposed"):
        img["suggested"] = m["proposed"]
    return img


def _rel(staging_path: Path) -> str:
    """The panel stores staging paths relative to the repo root."""
    p = Path(staging_path)
    if not p.is_absolute():
        return str(p)
    try:
        return str(p.resolve().relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(p)


def _key(c: str, e: str) -> Tuple[str, str]:
    return ((c or "").strip().lower(), (e or "").strip().lower())


def apply_matches(
    staging_path: Path,
    matches: List[Dict],
    method: str,
    *,
    session=None,
    backup_dir: Optional[Path] = None,
    dry_run: bool = False,
) -> Dict:
    staging_path = Path(staging_path)
    raw = staging_path.read_text(encoding="utf-8")
    data = json.loads(raw)
    entries = data["catawba_entries"]
    if len(entries) != len(matches):
        raise ValueError(f"{len(matches)} matches for {len(entries)} staging entries; re-run match first")
    for m in matches:
        if (entries[m["index"]].get("catawba") or "") != m["stored"]:
            raise ValueError(f"staging entry {m['index']} changed since matching; re-run match first")

    # One plan item per entry: what the staging entry and its panel row should become.
    plan = []
    for m in matches:
        e = entries[m["index"]]
        old = e.get("catawba") or ""
        new, queue, note, vstat = decide(m)
        plan.append({
            "index": m["index"], "old": old, "english": (e.get("english") or "").strip(), "new": new,
            "queue": queue, "note": note, "verification": vstat, "page": m.get("found_page"),
            "image": _image_with_choices(m),
        })
    stats = collections.Counter(p["verification"] for p in plan)

    db_stats = collections.Counter()
    if session is not None:
        from panel_api.db import PendingCatawbaLexicon, SourceDocument

        rel = _rel(staging_path)
        doc = session.query(SourceDocument).filter(SourceDocument.staging_path == rel).first()
        if doc is None:
            raise LookupError(f"No SourceDocument with staging_path={rel}")
        rows = session.query(PendingCatawbaLexicon).filter(PendingCatawbaLexicon.source_document_id == doc.id).all()
        by_key: Dict[Tuple[str, str], List] = collections.defaultdict(list)
        for r in rows:
            by_key[_key(r.catawba, r.english)].append(r)
        # Phase 1: resolve every entry to row objects using the ORIGINAL keys; each row used once.
        claimed = set()
        targets = []
        for item in plan:
            if not item["english"] or not item["old"].strip():
                continue
            pool = [r for r in by_key.get(_key(item["old"], item["english"]), []) if r.id not in claimed]
            if not pool:
                db_stats["no_panel_row"] += 1
                continue
            row = pool[0]
            claimed.add(row.id)
            targets.append((row, item))
        # Leftover duplicate rows (more panel rows than staging entries for a key) follow their
        # sibling's change, so they don't keep the old form and drift out of sync.
        sibling = {}
        for row, item in targets:
            sibling.setdefault(_key(row.catawba, row.english), item)
        for k, rs in by_key.items():
            if k in sibling:
                for r in rs:
                    if r.id not in claimed:
                        claimed.add(r.id)
                        targets.append((r, sibling[k]))
                        db_stats["duplicate_rows_followed"] += 1
        # Phase 2: write.
        for row, item in targets:
            row.catawba = item["new"].strip()
            if item["new"] != item["old"]:
                row.catawba_prev = item["old"]
            row.verification_status = item["verification"]
            row.source_image = json.dumps(item["image"], ensure_ascii=False) if item["image"] else None
            if item["queue"]:
                row.status = "pending"
                row.reviewer_notes = item["note"]
                db_stats["queued"] += 1
            else:
                db_stats["updated_kept_status"] += 1
        if dry_run:
            session.rollback()
        else:
            session.commit()

    if not dry_run:
        if backup_dir:
            Path(backup_dir).mkdir(parents=True, exist_ok=True)
            shutil.copy2(staging_path, Path(backup_dir) / f"{staging_path.stem}.before_{method}_{datetime.now():%Y%m%d%H%M%S}.json")
        for item in plan:
            e = entries[item["index"]]
            if item["new"] != item["old"]:
                e["catawba_prev"] = item["old"]
                e["catawba"] = item["new"]
            e["verification"] = {"method": method, "status": item["verification"], "page": item["page"]}
            if item["image"]:
                e["source_image"] = item["image"]
        indent = 2 if '\n  "' in raw else None
        staging_path.write_text(json.dumps(data, indent=indent, ensure_ascii=False) + ("\n" if raw.endswith("\n") else ""), encoding="utf-8")
    return {"entries": dict(stats), "panel": dict(db_stats), "dry_run": dry_run}


def check_staging_panel_agree(staging_path: Path, session) -> Dict:
    """After applying: staging (catawba, english) keys must equal the panel rows' keys, so a later
    staging sync neither duplicates nor deletes rows."""
    from panel_api.db import PendingCatawbaLexicon, SourceDocument

    staging_path = Path(staging_path)
    rel = _rel(staging_path)
    doc = session.query(SourceDocument).filter(SourceDocument.staging_path == rel).first()
    entries = json.loads(staging_path.read_text(encoding="utf-8"))["catawba_entries"]
    sk = collections.Counter(_key(e.get("catawba"), e.get("english")) for e in entries
                             if (e.get("catawba") or "").strip() and (e.get("english") or "").strip())
    dk = collections.Counter(_key(r.catawba, r.english) for r in
                             session.query(PendingCatawbaLexicon).filter(PendingCatawbaLexicon.source_document_id == doc.id))
    return {"equal": set(sk) == set(dk), "staging_only": len(set(sk) - set(dk)), "panel_only": len(set(dk) - set(sk)),
            "same_duplicate_counts": sk == dk}


def backfill_review_fields(staging_path: Path, matches: List[Dict], session=None) -> Dict:
    """Attach image locations (and the review fields) to entries that were applied before
    locations were recorded. ``matches`` must be index-aligned with the staging entries and come
    from the same readings; forms are not changed."""
    staging_path = Path(staging_path)
    raw = staging_path.read_text(encoding="utf-8")
    data = json.loads(raw)
    entries = data["catawba_entries"]
    if len(entries) != len(matches):
        raise ValueError("matches are not index-aligned with the staging entries")
    stats = collections.Counter()
    for m in matches:
        img = _image_with_choices(m)
        e = entries[m["index"]]
        if img:
            e["source_image"] = img
            stats["staging_with_image"] += 1
    if session is not None:
        from panel_api.db import PendingCatawbaLexicon, SourceDocument

        doc = session.query(SourceDocument).filter(SourceDocument.staging_path == _rel(staging_path)).first()
        rows = session.query(PendingCatawbaLexicon).filter(PendingCatawbaLexicon.source_document_id == doc.id).all()
        by_key: Dict[Tuple[str, str], List] = collections.defaultdict(list)
        for r in rows:
            by_key[_key(r.catawba, r.english)].append(r)
        for e in entries:
            for r in by_key.get(_key(e.get("catawba"), e.get("english")), []):
                r.source_image = json.dumps(e["source_image"], ensure_ascii=False) if e.get("source_image") else None
                r.verification_status = (e.get("verification") or {}).get("status") or r.verification_status
                if e.get("catawba_prev"):
                    r.catawba_prev = e["catawba_prev"]
                stats["panel_rows_updated"] += 1
        session.commit()
    indent = 2 if '\n  "' in raw else None
    staging_path.write_text(json.dumps(data, indent=indent, ensure_ascii=False) + ("\n" if raw.endswith("\n") else ""), encoding="utf-8")
    return dict(stats)
