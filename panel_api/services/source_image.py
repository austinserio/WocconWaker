"""Cut the page-image strip a Catawba entry was read from, so reviewers can compare print and text.

The location comes from the page re-reading (``pending_catawba_lexicon.source_image``: page plus the
strip's position as fractions of the page). Strips are rendered from the source PDF on demand and
cached under ``data/strip_cache``. When the PDF is not on this machine, it is fetched once from Drive
(service account) by the document's ``drive_file_id``.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Dict, Optional

from panel_api.db import PendingCatawbaLexicon, SourceDocument
from panel_api.services.document_files import resolve_pdf_path

log = logging.getLogger(__name__)
_REPO_ROOT = Path(__file__).resolve().parents[2]
CACHE_DIR = _REPO_ROOT / "data" / "strip_cache"
DPI = 250


class SourceImageUnavailable(Exception):
    pass


def locator_for(row: PendingCatawbaLexicon) -> Optional[Dict]:
    if row.source_image:
        try:
            loc = json.loads(row.source_image)
            if loc.get("page"):
                return loc
        except ValueError:
            pass
    if row.source_page:
        return {"page": int(row.source_page), "strip": None, "y0": 0.0, "y1": 1.0, "x0": 0.0, "x1": 1.0}
    return None


def widen(loc: Dict, context: int) -> Dict:
    """context=0: the strip; 1: plus half a strip above/below; 2: plus a whole strip; 3: whole page."""
    if context >= 3 or loc.get("strip") is None:
        return {**loc, "y0": 0.0, "y1": 1.0}
    h = float(loc["y1"]) - float(loc["y0"])
    pad = h * (0.5 * context)
    return {**loc, "y0": max(0.0, float(loc["y0"]) - pad), "y1": min(1.0, float(loc["y1"]) + pad)}


def _pdf_for(doc: SourceDocument) -> Path:
    path = resolve_pdf_path(doc)
    if path:
        return path
    drive_id = getattr(doc, "drive_file_id", None)
    if not drive_id:
        raise SourceImageUnavailable("The source PDF is not available on this server.")
    cached = CACHE_DIR / "pdf" / f"{drive_id}.pdf"
    if cached.is_file():
        return cached
    try:
        from drive_ingest import _build_drive_service, _get_credentials, fetch_pdf_bytes

        data = fetch_pdf_bytes(_build_drive_service(_get_credentials()), drive_id)
    except Exception as e:  # credentials missing, no access, not a PDF
        log.warning("Could not fetch PDF %s from Drive: %s", drive_id, e)
        raise SourceImageUnavailable("The source PDF is not on this server and could not be fetched from Drive.") from e
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_bytes(data)
    return cached


def render_strip(db, row: PendingCatawbaLexicon, context: int = 0) -> Path:
    loc = locator_for(row)
    if not loc:
        raise SourceImageUnavailable("No page location is recorded for this entry.")
    doc = db.get(SourceDocument, row.source_document_id) if row.source_document_id else None
    if doc is None:
        raise SourceImageUnavailable("This entry has no source document.")
    loc = widen(loc, context)
    key = f"p{int(loc['page']):03d}_{float(loc['y0']):.4f}_{float(loc['y1']):.4f}_{float(loc.get('x0', 0)):.3f}_{float(loc.get('x1', 1)):.3f}_{DPI}.png"
    out = CACHE_DIR / doc.id / key
    if out.is_file():
        return out
    import fitz

    pdf = fitz.open(_pdf_for(doc))
    pno = int(loc["page"]) - 1
    if not 0 <= pno < len(pdf):
        raise SourceImageUnavailable(f"Page {loc['page']} is outside the PDF ({len(pdf)} pages).")
    page = pdf[pno]
    r = page.rect
    clip = fitz.Rect(r.width * float(loc.get("x0", 0)), r.height * float(loc["y0"]),
                     r.width * float(loc.get("x1", 1)), r.height * float(loc["y1"]))
    out.parent.mkdir(parents=True, exist_ok=True)
    page.get_pixmap(matrix=fitz.Matrix(DPI / 72, DPI / 72), clip=clip, alpha=False).save(str(out))
    return out
