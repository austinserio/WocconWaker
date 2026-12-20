"""Match stored entries to verified page readings. The proposed form is always copied from a
reading, never retyped.

Statuses (``base`` + optional ``+variants`` when the same letters appear on the page with
different marks — the most common form is proposed, but the entry should be reviewed):
  unchanged          stored form equals the reading
  apostrophe_style   only ’ vs ' style differs
  marks_differ       same letters, different marks  -> reading's form proposed
  letters_differ     found only after undoing a known legacy extraction error (sheet.legacy_ocr_fixes)
  fuzzy              a close but different word on the page (>= 0.8 similarity) -> review
  not_found          nothing on the page (or anywhere, if no page) -> review
"""
from __future__ import annotations

import collections
import difflib
from typing import Dict, List, Optional, Tuple

from .readings import Readings

CONFIDENT = {"unchanged", "apostrophe_style", "marks_differ", "letters_differ"}


def _page_of(entry: Dict) -> Optional[int]:
    v = entry.get("source_page")
    try:
        return int(str(v).split("-")[0])
    except (TypeError, ValueError):
        return None


class Matcher:
    def __init__(self, readings: Readings, page_window: int = 1, fuzzy_min: float = 0.8):
        self.r = readings
        self.s = readings.sheet
        self.window = page_window
        self.fuzzy_min = fuzzy_min
        self.index = readings.by_letters()

    def _pages_near(self, page: Optional[int]) -> List[int]:
        if not page:
            return sorted(self.r.tokens)
        return [p for p in range(page - self.window, page + self.window + 1) if p in self.r.tokens]

    def _find_word(self, form: str, page: Optional[int]) -> Tuple[str, Optional[str], Optional[int], List[str]]:
        L = self.s.letters(form)
        if not L:
            return "empty", None, None, []
        hits = self.index.get(L, {})
        if page:
            near = {k: v for k, v in hits.items() if abs(k[0] - page) <= self.window}
            hits = near or hits
        if hits:
            forms = collections.Counter()
            for (_p, t), n in hits.items():
                forms[t] += n
            best = forms.most_common(1)[0][0]
            pg = next(p for (p, t) in hits if t == best)
            return "found", best, pg, sorted(forms)
        pool = [t for p in self._pages_near(page) for t in self.r.tokens[p]]
        best = max(pool, key=lambda t: difflib.SequenceMatcher(None, L, self.s.letters(t)).ratio(), default=None)
        if best is not None and difflib.SequenceMatcher(None, L, self.s.letters(best)).ratio() >= self.fuzzy_min:
            pg = next((p for p in self._pages_near(page) if best in self.r.tokens[p]), page)
            return "fuzzy", best, pg, [best]
        return "not_found", None, None, []

    def _find_phrase(self, form: str, page: Optional[int]):
        Ls = [self.s.letters(w) for w in form.split()]
        cand = []
        for p in self._pages_near(page):
            for toks in self.r.lines[p]:
                tl = [self.s.letters(t) for t in toks]
                for i in range(len(tl) - len(Ls) + 1):
                    if tl[i:i + len(Ls)] == Ls:
                        cand.append((p, " ".join(toks[i:i + len(Ls)])))
        if not cand:
            return "not_found", None, None, []
        forms = collections.Counter(c[1] for c in cand)
        best = forms.most_common(1)[0][0]
        return "found", best, next(p for p, f in cand if f == best), sorted(forms)

    def find(self, form: str, page: Optional[int]):
        res = self._find_phrase(form, page) if len(form.split()) > 1 else self._find_word(form, page)
        if res[0] in ("not_found", "fuzzy") and self.s.legacy_ocr_fixes:
            fixed = form
            for a, b in self.s.legacy_ocr_fixes:
                fixed = fixed.replace(a, b)
            if fixed != form:
                res2 = self._find_phrase(fixed, page) if len(fixed.split()) > 1 else self._find_word(fixed, page)
                if res2[0] == "found":
                    return ("legacy_fixed",) + res2[1:]
                if res2[0] == "fuzzy" and res[0] == "not_found":
                    return res2
        return res

    def match_entry(self, entry: Dict, form_key: str = "catawba") -> Dict:
        stored = entry.get(form_key) or ""
        page = _page_of(entry)
        st, prop, pg, alts = self.find(stored, page)
        if st in ("found", "legacy_fixed"):
            if self.s.clean(stored) == prop:
                base = "unchanged"
            elif self.s.same_apart_from_apostrophe_style(stored, prop):
                base = "apostrophe_style"
            elif st == "legacy_fixed" or self.s.letters(stored) != self.s.letters(prop):
                base = "letters_differ"
            else:
                base = "marks_differ"
            status = base + ("+variants" if len(set(alts)) > 1 else "")
        else:
            status = st
        variants = alts if len(set(alts)) > 1 else []
        return {"stored": stored, "english": entry.get("english"), "cited_page": page, "status": status,
                "proposed": prop, "found_page": pg, "variants_on_page": variants,
                # where to look on the page image: the strip the reading came from, or the whole page
                "source_image": self.r.locator(pg, prop) if prop else self.r.locator(page),
                "variant_images": {v: self.r.locator(pg, v) for v in variants}}


def match_entries(readings: Readings, entries: List[Dict], form_key: str = "catawba") -> List[Dict]:
    m = Matcher(readings)
    out = []
    for i, e in enumerate(entries):
        row = m.match_entry(e, form_key)
        row["index"] = i
        out.append(row)
    return out


def summarize(matches: List[Dict]) -> Dict[str, int]:
    c = collections.Counter(m["status"].split("+")[0] for m in matches)
    c["with_variants"] = sum("+variants" in m["status"] for m in matches)
    return dict(c)
