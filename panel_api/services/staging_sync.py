"""Register filesystem staging JSON as library documents and import Catawba pending rows."""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy.orm import Session

from content_language import CATAWBA, CONTEXT, WOCCON, classify_path
from panel_api.db import PendingCatawbaLexicon, SourceDocument
from panel_api.services.ingest import parse_drive_file_id

log = logging.getLogger("staging_sync")

STAGING_SKIP = frozenset({"sync_state.json", "manifest.json"})
DEFAULT_CATAWBA_STAGING = Path("woccon_language/catawba_staging")
DEFAULT_WOCCON_STAGING = Path("woccon_language/drive_staging_local")
FALLBACK_WOCCON_STAGING = Path("woccon_language/drive_staging")
REVIEW_QUEUE_PATH = Path("data/catawba_link_review_queue.json")


def _catawba_staging_dir() -> Path:
    raw = (os.getenv("CATAWBA_STAGING_DIR") or "").strip()
    return Path(raw) if raw else DEFAULT_CATAWBA_STAGING


def _woccon_staging_dirs() -> List[Path]:
    dirs: List[Path] = []
    raw = (os.getenv("DRIVE_STAGING_DIR") or "").strip()
    if raw:
        dirs.append(Path(raw))
    else:
        if DEFAULT_WOCCON_STAGING.is_dir():
            dirs.append(DEFAULT_WOCCON_STAGING)
        if FALLBACK_WOCCON_STAGING.is_dir() and FALLBACK_WOCCON_STAGING not in dirs:
            dirs.append(FALLBACK_WOCCON_STAGING)
    return dirs


def _iter_staging_files() -> Iterable[Tuple[str, Path, str]]:
    """Yield (relative_path, absolute_path, content_language) for each staging JSON."""
    for path in sorted(_catawba_staging_dir().glob("*.json")):
        if path.name in STAGING_SKIP:
            continue
        yield str(path.as_posix()), path, CATAWBA

    seen_paths: set[str] = set()
    for staging_dir in _woccon_staging_dirs():
        for path in sorted(staging_dir.glob("*.json")):
            if path.name in STAGING_SKIP:
                continue
            rel = str(path.as_posix())
            if rel in seen_paths:
                continue
            seen_paths.add(rel)
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                language = classify_path(path.stem)
            else:
                language = data.get("content_language") or classify_path(data.get("source_path") or path.stem)
            yield rel, path, language


def _title_from_staging(relpath: str, data: dict) -> str:
    source_path = (data.get("source_path") or "").strip()
    if source_path:
        name = source_path.split("/")[-1]
        for suffix in (".pdf", ".json", ".docx", ".txt"):
            if name.lower().endswith(suffix):
                name = name[: -len(suffix)]
        return name.replace("_", " ").strip() or Path(relpath).stem
    stem = Path(relpath).stem
    if " " in stem:
        stem = stem.split(" ", 1)[-1]
    return stem.replace("_", " ").strip() or relpath


def _short_title_from_filename(title: str) -> Optional[str]:
    m = re.match(r"^([A-Za-z]+)-(.+)-(\d{4})", title.replace(" ", "-"))
    if m:
        return f"{m.group(1)} {m.group(3)}"
    return None


def _year_from_title(title: str) -> Optional[str]:
    m = re.search(r"\b(1[67]\d{2}|18\d{2}|19\d{2}|20\d{2})\b", title)
    return m.group(1) if m else None


def _source_type_for(language: str) -> str:
    if language == CATAWBA:
        return "catawba_staging"
    if language == CONTEXT:
        return "context_staging"
    return "woccon_staging"


def _find_existing_document(
    db: Session, *, staging_path: str, drive_file_id: Optional[str], language: str
) -> Optional[SourceDocument]:
    doc = db.query(SourceDocument).filter(SourceDocument.staging_path == staging_path).first()
    if doc:
        return doc
    if drive_file_id:
        doc = (
            db.query(SourceDocument)
            .filter(SourceDocument.drive_file_id == drive_file_id)
            .order_by(SourceDocument.created_at.desc())
            .first()
        )
        if doc and (getattr(doc, "content_language", None) or WOCCON) == language:
            return doc
    return None


def _ensure_staging_document(
    db: Session,
    relpath: str,
    data: dict,
    language: str,
) -> Tuple[SourceDocument, bool]:
    drive_file_id = parse_drive_file_id(data.get("source_url") or "")
    doc = _find_existing_document(db, staging_path=relpath, drive_file_id=drive_file_id, language=language)
    created = doc is None
    title = _title_from_staging(relpath, data)
    source_type = _source_type_for(language)

    if doc is None:
        doc = SourceDocument(
            title=title,
            source_type=source_type,
            source_url=data.get("source_url"),
            drive_file_id=drive_file_id,
            staging_path=relpath,
            content_language=language,
            status="ready",
            progress_pct=100,
            progress_message="Registered from staging file",
        )
        doc.short_title = _short_title_from_filename(title)
        doc.year = _year_from_title(title)
        db.add(doc)
        db.flush()
    else:
        doc.staging_path = relpath
        if doc.source_type in ("catawba_staging", "woccon_staging", "context_staging") or not doc.drive_file_id:
            doc.content_language = language
        if doc.source_type in ("catawba_staging", "woccon_staging", "context_staging") and not doc.drive_file_id:
            doc.source_type = source_type
        if not doc.title or doc.title == doc.id:
            doc.title = title
        if doc.status in (None, "processing", "failed") and doc.source_type in (
            "catawba_staging",
            "woccon_staging",
            "context_staging",
        ):
            doc.status = "ready"
            doc.progress_pct = 100
            doc.progress_message = "Registered from staging file"
        if not doc.drive_file_id and drive_file_id:
            doc.drive_file_id = drive_file_id
        if not doc.source_url and data.get("source_url"):
            doc.source_url = data.get("source_url")
    return doc, created


def _entry_key(catawba: str, english: str) -> Tuple[str, str]:
    return (catawba.strip().lower(), english.strip().lower())


def import_catawba_pending_rows(db: Session, doc: SourceDocument, data: dict) -> int:
    """Replace pending/modified Catawba rows for this document from staging JSON."""
    entries = data.get("catawba_entries") or []
    if not entries:
        return 0

    existing = (
        db.query(PendingCatawbaLexicon)
        .filter(PendingCatawbaLexicon.source_document_id == doc.id)
        .all()
    )
    by_key = {_entry_key(r.catawba, r.english): r for r in existing}
    seen: set[Tuple[str, str]] = set()
    imported = 0

    for raw in entries:
        catawba = (raw.get("catawba") or "").strip()
        english = (raw.get("english") or "").strip()
        if not catawba or not english:
            continue
        key = _entry_key(catawba, english)
        if key in seen:
            continue
        seen.add(key)
        row = by_key.get(key)
        if row is None:
            row = PendingCatawbaLexicon(
                source_document_id=doc.id,
                catawba=catawba,
                english=english,
                pos=(raw.get("pos") or "unknown").strip() or "unknown",
                woccon_cited=(raw.get("woccon_cited") or None),
                source_url=data.get("source_url") or doc.source_url,
                status="pending",
                provenance_status=raw.get("provenance_status") or "inferred",
            )
            db.add(row)
            imported += 1
        elif row.status in ("pending", "modified"):
            row.catawba = catawba
            row.english = english
            row.pos = (raw.get("pos") or row.pos or "unknown").strip() or "unknown"
            row.woccon_cited = raw.get("woccon_cited") or row.woccon_cited
            row.source_page = raw.get("source_page")
            row.source_page_end = raw.get("source_page_end")
            row.source_excerpt = raw.get("source_excerpt")
            row.source_chunk_index = raw.get("source_chunk_index")
            row.provenance_status = raw.get("provenance_status") or row.provenance_status
        else:
            continue
        row.source_page = raw.get("source_page")
        row.source_page_end = raw.get("source_page_end")
        row.source_excerpt = raw.get("source_excerpt")
        row.source_chunk_index = raw.get("source_chunk_index")

    stale_ids = [
        r.id
        for key, r in by_key.items()
        if key not in seen and r.status in ("pending", "modified")
    ]
    if stale_ids:
        db.query(PendingCatawbaLexicon).filter(PendingCatawbaLexicon.id.in_(stale_ids)).delete(
            synchronize_session=False
        )

    return imported


def counts_from_staging_file(staging_path: Optional[str]) -> Optional[dict]:
    if not staging_path:
        return None
    path = Path(staging_path)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    vocab = len(data.get("catawba_entries") or data.get("lexicon_entries") or [])
    grammar = len(data.get("grammar_notes") or [])
    pronunciation = len(data.get("pronunciation_notes") or [])
    cultural = len(data.get("cultural_notes") or [])
    return {
        "vocabulary": vocab,
        "grammar": grammar,
        "pronunciation": pronunciation,
        "cultural": cultural,
    }


def load_link_review_stats() -> Optional[dict]:
    if not REVIEW_QUEUE_PATH.is_file():
        return None
    try:
        data = json.loads(REVIEW_QUEUE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    items = data.get("items") or data.get("queue") or []
    if isinstance(items, dict):
        items = list(items.values())
    return {
        "queue_path": str(REVIEW_QUEUE_PATH),
        "total": len(items),
        "scholar_conflict": sum(1 for i in items if i.get("reason") == "scholar_conflict"),
        "gloss_only": sum(1 for i in items if i.get("reason") == "gloss_only"),
        "generated_at": data.get("generated_at"),
    }


def sync_staging_from_filesystem(
    db: Session,
    *,
    import_catawba_pending: bool = True,
) -> Dict[str, Any]:
    summary: Dict[str, Any] = {
        "documents_registered": 0,
        "documents_updated": 0,
        "catawba_pending_imported": 0,
        "catawba_sources": 0,
        "woccon_sources": 0,
        "context_sources": 0,
        "errors": [],
    }

    for relpath, abspath, language in _iter_staging_files():
        try:
            data = json.loads(abspath.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            summary["errors"].append(f"{relpath}: {e}")
            continue

        doc, created = _ensure_staging_document(db, relpath, data, language)
        if created:
            summary["documents_registered"] += 1
        else:
            summary["documents_updated"] += 1

        if language == CATAWBA:
            summary["catawba_sources"] += 1
            if import_catawba_pending:
                # Lexicon only: grammar/pronunciation/cultural notes stay in staging JSON
                # (no PendingRule import — source-material gate in panel ingest).
                summary["catawba_pending_imported"] += import_catawba_pending_rows(db, doc, data)
        elif language == CONTEXT:
            summary["context_sources"] += 1
        else:
            summary["woccon_sources"] += 1

    db.commit()
    log.info("Staging sync: %s", summary)
    return summary
