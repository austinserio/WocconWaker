"""Zoomed single-word reads: the check for marks a strip read blurs.

Strip reads miss marks that are a few pixels in the scan (Speck's stress tick stacked over a
length dot, ``'·``). A word cropped tight and rendered large is read with only that word in view.
Word boxes come from the PDF's own text layer: its letters are often wrong (diacritic-stripped
OCR), but its boxes are good enough to crop from.
"""
from __future__ import annotations

import difflib
from typing import Dict, List, Tuple

from .notation import Sheet

WORD_NOTE = ("\n\nThis image shows ONE word cropped from such a page, enlarged; parts of neighbouring "
             "words may show at the edges. Transcribe only the word in the centre, exactly as printed, "
             "with every mark. Output only that word.")


def candidate_boxes(page, sheet: Sheet, target: str, top: int = 3) -> List[Tuple[float, Tuple[float, float, float, float], str]]:
    """Text-layer word boxes most like ``target`` by letters: [(ratio, bbox, text_layer_word)]."""
    want = sheet.letters(target)
    scored = []
    for w in page.get_text("words"):
        r = difflib.SequenceMatcher(None, want, sheet.letters(w[4])).ratio()
        scored.append((r, (w[0], w[1], w[2], w[3]), w[4]))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[:top]


def crop_word(page, bbox, dpi: int = 800, pad_x: float = 0.25, pad_top: float = 0.9, pad_bottom: float = 0.6):
    """Render a word box with room above (raised marks) and below (nasal hooks)."""
    import fitz

    x0, y0, x1, y1 = bbox
    h, w = y1 - y0, x1 - x0
    clip = fitz.Rect(x0 - w * pad_x / 2 - 2, y0 - h * pad_top, x1 + w * pad_x / 2 + 2, y1 + h * pad_bottom)
    clip &= page.rect
    return page.get_pixmap(matrix=fitz.Matrix(dpi / 72, dpi / 72), clip=clip, alpha=False)


def best_reading(sheet: Sheet, target: str, readings: List[str]) -> Dict:
    """The crop reading closest to ``target`` by letters, and whether its marks match."""
    if not readings:
        return {"reading": None, "exact_markclass": False}
    r = max(readings, key=lambda t: difflib.SequenceMatcher(None, sheet.letters(target), sheet.letters(t)).ratio())
    return {"reading": r, "exact_markclass": sheet.markclass(r.strip().rstrip(".,;:")) == sheet.markclass(target)}
