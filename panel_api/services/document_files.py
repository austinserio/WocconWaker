"""Resolve local PDF and staging JSON paths for library documents."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional, Tuple

from panel_api.db import SourceDocument

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _repo_path(raw: str) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else _REPO_ROOT / p


def staging_file_path(doc: SourceDocument) -> Optional[Path]:
    rel = getattr(doc, "staging_path", None)
    if not rel:
        return None
    path = _repo_path(rel)
    return path if path.is_file() else None


def _source_path_from_staging(staging: Path) -> Optional[str]:
    try:
        data = json.loads(staging.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return (data.get("source_path") or "").strip() or None


def _pdf_from_manifest(source_path: str) -> Optional[Path]:
    from drive_ingest_archive import load_manifest, sources_dir

    basename = Path(source_path).name.lower()
    if not basename:
        return None
    entries = load_manifest().get("entries") or {}
    for entry in entries.values():
        path = (entry.get("path") or "").strip()
        if not path:
            continue
        if Path(path).name.lower() != basename:
            continue
        local_file = (entry.get("local_file") or "").strip()
        if not local_file:
            continue
        candidate = Path(sources_dir()) / local_file
        if candidate.is_file() and candidate.suffix.lower() == ".pdf":
            return candidate
    return None


def _pdf_from_local_dirs(filename: str) -> Optional[Path]:
    """Check optional local Catawba upload dirs (not archived to Drive ingest)."""
    dirs = []
    for key in ("CATAWBA_LOCAL_DIR", "CATAWBA_UPLOAD_DIR"):
        raw = (os.getenv(key) or "").strip()
        if raw:
            dirs.append(Path(raw).expanduser())
    for base in dirs:
        if not base.is_dir():
            continue
        for candidate in base.rglob(filename):
            if candidate.is_file():
                return candidate
    return None


def resolve_pdf_path(doc: SourceDocument) -> Optional[Path]:
    if doc.local_path:
        path = Path(doc.local_path)
        if path.is_file():
            return path

    staging = staging_file_path(doc)
    source_path = _source_path_from_staging(staging) if staging else None
    if source_path:
        found = _pdf_from_manifest(source_path)
        if found:
            return found
        found = _pdf_from_local_dirs(Path(source_path).name)
        if found:
            return found

    return None


def document_file_availability(doc: SourceDocument) -> Tuple[bool, bool]:
    """Return (has_pdf, has_staging)."""
    has_staging = staging_file_path(doc) is not None
    has_pdf = resolve_pdf_path(doc) is not None or bool(
        doc.source_url and not doc.local_path
    )
    return has_pdf, has_staging
