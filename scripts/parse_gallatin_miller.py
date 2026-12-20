#!/usr/bin/env python3
"""Parse Miller Catawba forms from Gallatin (1836) comparative vocabulary column VII.

Reads vision-OCR cache for Archaeologia Americana Vol. II and extracts tribe #41
(Catawba, J. L. Miller) from Vocabulary No. I, printed pp. 310–366 (PDF ~352–408).

    python scripts/parse_gallatin_miller.py
    python scripts/parse_gallatin_miller.py --cache data/catawba_ocr/Gallatin-ArchaeologiaAmericana-Vol2-1836_p352-408.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DEFAULT_CACHE = ROOT / "data/catawba_ocr/Gallatin-ArchaeologiaAmericana-Vol2-1836_p352-408.json"
STAGING = ROOT / "woccon_language/catawba_staging"
SOURCE_PATH = "Catawba Language/Gallatin-ArchaeologiaAmericana-Vol2-1836.pdf"

# PDF page index (0-based) -> printed page number for Miller vocabulary block.
PDF_START, PDF_END = 352, 408
PRINTED_OFFSET = 42  # printed = pdf_page - 42 for this block

SKIP_HEADER = re.compile(
    r"^(A SYNOPSIS|VOCABULAR|NO\.|\d+$|VOL\.|\[iNTROD|\d+\s+A SYNOPSIS)",
    re.I,
)
GLOSS_INLINE = re.compile(
    r"\b([A-Z][A-Za-z0-9\s,\-/']{1,50})\."
)
ROMAN_NUMERAL = re.compile(
    r"^(I{1,3}|IV|VI{0,3}|IX|X{0,3}|XI{0,3}|XII{0,3}|XIII|XIV|XV|XVI{0,3}|XVII|XVIII)$",
    re.I,
)
VIII_START = re.compile(r"^VIII\.\s*\d+", re.I)
ROMAN_SECTION = re.compile(
    r"^(I{1,3}|IV|VI{0,3}|IX|X{0,3}|XI{0,3}|XII{0,3}|XIII|XIV|XV|XVI{0,3}|XVII|XVIII)\.\s*\d+",
    re.I,
)
VII_START = re.compile(r"^VII\.\s*41\b(.*)$", re.I)

# Fallback: known Miller forms on pages where column OCR collapsed (printed page -> gloss -> regex).
PAGE_FORM_HINTS = {
    351: [("Cold", r"chehuh\s*chara|chehuhcheara")],
    363: [("To Eat", r"\bnoyah\b"), ("To Drink", r"\bdehashnowya\b")],
}


def _clean_form(token: str) -> Optional[str]:
    t = token.strip().rstrip(",.;")
    # Drop trailing authority tags: ", B" / "B." already stripped; remove "(he)" etc.
    t = re.sub(r"\s*,\s*[A-Z]\.?$", "", t).strip()
    if not t or ROMAN_NUMERAL.match(t):
        return None
    if t.lower() in {"c", "b", "h", "s", "g", "w", "d", "p", "t", "j", "m", "k", "e", "v", "l", "pl"}:
        return None
    if ROMAN_SECTION.match(t):
        return None
    if re.match(r"^\d+$", t):
        return None
    if len(t) < 2 and t.isalpha():
        return None
    return t


def _extract_glosses(text: str) -> List[str]:
    glosses: List[str] = []
    header_lines: List[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or SKIP_HEADER.match(line):
            continue
        if ROMAN_SECTION.match(line) or line.upper().startswith("VII."):
            break
        header_lines.append(line)

    header_blob = " ".join(header_lines)
    for m in GLOSS_INLINE.finditer(header_blob):
        g = m.group(1).strip()
        if g in {"I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII"}:
            continue
        if len(g) < 3:
            continue
        title = g.title() if g.isupper() else g
        if title not in glosses:
            glosses.append(title)
    return glosses


def _extract_vii_forms(text: str) -> List[str]:
    lines = text.splitlines()
    forms: List[str] = []
    in_vii = False
    for line in lines:
        raw = line.strip()
        if not raw:
            continue
        if VIII_START.match(raw):
            break
        m = VII_START.match(raw)
        if m:
            in_vii = True
            rest = m.group(1).strip()
            if rest:
                for part in re.split(r"\s*,\s*[A-Z]\.\s*", rest):
                    for tok in re.split(r"\s+", part):
                        cleaned = _clean_form(tok)
                        if cleaned:
                            forms.append(cleaned)
            continue
        if in_vii:
            if ROMAN_SECTION.match(raw):
                break
            for part in re.split(r"\s*,\s*[A-Z]\.\s*", raw):
                # Keep hyphenated Miller forms intact (e.g. dip-kurra, pukte-arra).
                for tok in re.split(r"(?<![A-Za-z])+(?<=[a-z]),(?=[A-Z])|\s+", part):
                    if not tok:
                        continue
                    cleaned = _clean_form(tok)
                    if cleaned:
                        forms.append(cleaned)
    return forms


def _hint_forms(text: str, printed: int) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    for gloss, pattern in PAGE_FORM_HINTS.get(printed, []):
        m = re.search(pattern, text, re.I)
        if m:
            out.append((gloss, m.group(0)))
    return out


def _align_forms_to_glosses(forms: List[str], gloss_count: int) -> List[str]:
    """Merge split OCR tokens (e.g. dip + kurra) when we have extra forms."""
    out = list(forms)
    while gloss_count > 0 and len(out) > gloss_count:
        out[-2] = f"{out[-2]}-{out[-1]}"
        out.pop()
    return out


def _printed_page(pdf_page: int) -> int:
    return pdf_page - PRINTED_OFFSET


def parse_pages(pages: list, page_range: Tuple[int, int]) -> List[dict]:
    entries: List[dict] = []
    start, end = page_range
    for pdf_page in range(start, end + 1):
        idx = pdf_page - 1
        if idx < 0 or idx >= len(pages):
            continue
        text = pages[idx] or ""
        glosses = _extract_glosses(text)
        forms = _align_forms_to_glosses(_extract_vii_forms(text), len(glosses))
        printed = _printed_page(pdf_page)
        if not glosses and not forms:
            continue
        # Pair glosses with forms; allow fewer forms (Miller gaps).
        for i, gloss in enumerate(glosses):
            form = forms[i] if i < len(forms) else None
            if not form:
                continue
            pos = "numeral" if gloss.lower() in {
                "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
                "ten", "eleven", "twelve", "twenty", "thirty", "one hundred", "thousand",
            } or "number" in gloss.lower() else None
            entries.append(
                {
                    "catawba": form,
                    "english": gloss,
                    "pos": pos,
                    "woccon_cited": None,
                    "source_page": printed,
                    "source_excerpt": f"{gloss}, {form}.",
                    "extraction_method": "parser",
                }
            )
        for gloss, form in _hint_forms(text, printed):
            entries.append(
                {
                    "catawba": form,
                    "english": gloss,
                    "pos": None,
                    "woccon_cited": None,
                    "source_page": printed,
                    "source_excerpt": f"{gloss}, {form}.",
                    "extraction_method": "parser_hint",
                }
            )
    return entries


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    ap.add_argument("--write", action="store_true", default=True)
    args = ap.parse_args()

    if not args.cache.exists():
        print(f"OCR cache not found: {args.cache}", file=sys.stderr)
        return 1

    data = json.loads(args.cache.read_text(encoding="utf-8"))
    pages = data.get("pages") or []
    entries = parse_pages(pages, (PDF_START, PDF_END))

    # Dedupe by (english, catawba) keeping first occurrence.
    seen = set()
    unique: List[dict] = []
    for e in entries:
        key = (e["english"].lower(), e["catawba"].lower())
        if key in seen:
            continue
        seen.add(key)
        unique.append(e)

    out = {
        "source_path": SOURCE_PATH,
        "source_url": None,
        "content_language": "catawba",
        "lexicon_entries": [],
        "grammar_notes": [],
        "pronunciation_notes": [],
        "cultural_notes": [],
        "catawba_entries": unique,
        "audit": {
            "raw_lexicon_count": 0,
            "kept_lexicon_count": 0,
            "kept_catawba_count": len(unique),
            "extraction_method": "gallatin_miller_parser",
            "pdf_page_range": [PDF_START, PDF_END],
            "printed_page_range": [_printed_page(PDF_START), _printed_page(PDF_END)],
        },
    }

    staging_name = "Catawba Language_Gallatin-ArchaeologiaAmericana-Vol2-1836.pdf.json"
    staging_path = STAGING / staging_name
    staging_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {len(unique)} Catawba entries -> {staging_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
