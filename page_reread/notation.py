"""Per-source notation sheets and the Unicode normalization built from them.

A sheet (``page_reread/sheets/<id>.json``) says which character to write for each printed mark,
which look-alike code points to fold together, and which systematic errors the old extraction
made (``legacy_ocr_fixes``, used only to *find* a corrupted stored word, never to write one).
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Tuple

SHEETS_DIR = Path(__file__).resolve().parent / "sheets"
LETTER_EXTRA = "əɔ"  # non-ASCII letters that carry identity; raised marks such as ʿ are marks


@dataclass
class Sheet:
    id: str
    title: str
    source_description: str
    layout_note: str = ""
    marks: List[Tuple[str, str]] = field(default_factory=list)
    folds: List[Tuple[str, str]] = field(default_factory=list)
    apostrophe_class: str = "'"
    legacy_ocr_fixes: List[Tuple[str, str]] = field(default_factory=list)
    calibration: Dict[str, float] = field(default_factory=dict)

    # --- normalization -------------------------------------------------------------------
    def clean(self, s: str | None) -> str:
        """NFC + fold look-alike code points. Keeps every real mark."""
        out = unicodedata.normalize("NFC", s or "")
        for a, b in self.folds:
            out = out.replace(a, b)
        return unicodedata.normalize("NFC", out)

    def markclass(self, s: str | None) -> str:
        """clean() + treat every apostrophe-like raised mark as one class (for grading only)."""
        out = self.clean(s)
        for c in self.apostrophe_class:
            out = out.replace(c, "'")
        return re.sub(r"'+", "'", out)

    def letters(self, s: str | None) -> str:
        """Letters only: no marks, no case. Used to find the same word with different marks."""
        t = unicodedata.normalize("NFD", self.markclass(s))
        t = "".join(c for c in t if not unicodedata.combining(c))
        return re.sub(rf"[^a-z{LETTER_EXTRA}]", "", t.lower())

    def same_apart_from_apostrophe_style(self, a: str, b: str) -> bool:
        def fold(x: str) -> str:
            x = self.clean(x)
            for c in "’ʼ′´`":
                x = x.replace(c, "'")
            return x.replace('"', "''").replace("”", "''")
        return fold(a) == fold(b)

    def verbatim_in(self, form: str, text: str) -> bool:
        """True when ``form`` appears in ``text`` character for character (after look-alike folds)."""
        f = self.clean(form).strip()
        return bool(f) and f in self.clean(text)

    # --- prompt --------------------------------------------------------------------------
    def mark_table(self) -> str:
        width = max((len(d) for d, _ in self.marks), default=0)
        return "\n".join(f"- {d.ljust(width)}  {c}" for d, c in self.marks)


def load_sheet(sheet_id: str = "default") -> Sheet:
    path = SHEETS_DIR / f"{sheet_id}.json"
    if not path.is_file():
        raise FileNotFoundError(f"No notation sheet {path}. Available: {available_sheets()}")
    return load_sheet_file(path)


def load_sheet_file(path: Path) -> Sheet:
    """Load a sheet from any path, e.g. an archived version kept to reproduce an earlier run
    (``page_reread/sheets/archive/<id>_<date>.json``)."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return Sheet(
        id=raw["id"],
        title=raw.get("title", raw["id"]),
        source_description=raw.get("source_description", "pages of a scanned source"),
        layout_note=raw.get("layout_note", ""),
        marks=[tuple(m) for m in raw.get("marks", [])],
        folds=[tuple(f) for f in raw.get("folds", [])],
        apostrophe_class=raw.get("apostrophe_class", "'"),
        legacy_ocr_fixes=[tuple(f) for f in raw.get("legacy_ocr_fixes", [])],
        calibration=raw.get("calibration", {}),
    )


def available_sheets() -> List[str]:
    return sorted(p.stem for p in SHEETS_DIR.glob("*.json"))
