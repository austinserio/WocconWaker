"""Load reader transcriptions back into page-indexed tokens and lines, remembering which strip
each word was read from so a reviewer can be shown the image."""
from __future__ import annotations

import collections
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from .notation import Sheet

TOKEN = re.compile(r"[^\s,.;:!?\"“”()\[\]⟨⟩<>]+")
STRIP_NAME = re.compile(r"p(\d{3})_(\d+)\.txt$")


@dataclass
class Readings:
    sheet: Sheet
    strips_per_page: int = 6
    overlap: float = 0.03
    x_range: Sequence[float] = (0.0, 1.0)
    tokens: Dict[int, List[str]] = field(default_factory=lambda: collections.defaultdict(list))
    lines: Dict[int, List[List[str]]] = field(default_factory=lambda: collections.defaultdict(list))
    text: Dict[int, str] = field(default_factory=lambda: collections.defaultdict(str))
    # (page, token) -> [(strip, line within strip), ...] in reading order
    where: Dict[Tuple[int, str], List[Tuple[Optional[int], int]]] = field(default_factory=lambda: collections.defaultdict(list))

    def add(self, page: int, raw: str, strip: Optional[int] = None) -> None:
        self.text[page] += raw + "\n"
        for line_no, ln in enumerate(raw.splitlines()):
            ln = ln.replace("[cut]", "")
            toks = []
            for t in TOKEN.findall(ln):
                t = self.sheet.clean(t).lstrip("‘“")
                if len(t) > 2 and t.startswith("'") and t.endswith("'"):
                    t = t.strip("'")  # quotation marks around a word, not raised marks
                if self.sheet.letters(t):
                    toks.append(t)
                    self.where[(page, t)].append((strip, line_no))
            self.tokens[page] += toks
            self.lines[page].append(toks)

    def by_letters(self) -> Dict[str, collections.Counter]:
        idx: Dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
        for p, toks in self.tokens.items():
            for t in toks:
                idx[self.sheet.letters(t)][(p, t)] += 1
        return idx

    def locator(self, page: Optional[int], token: Optional[str] = None) -> Optional[Dict]:
        """Where on the page image a word was read: page + strip geometry (fractions of the page).

        Without a token (or when the token's strip is unknown) the whole page is returned.
        """
        if not page:
            return None
        strip = None
        if token is not None:
            hits = self.where.get((page, token)) or []
            strip = next((s for s, _ in hits if s is not None), None)
        if strip is None:
            return {"page": page, "strip": None, "y0": 0.0, "y1": 1.0, "x0": self.x_range[0], "x1": self.x_range[1]}
        h = 1.0 / self.strips_per_page
        line = next((ln for s, ln in self.where[(page, token)] if s == strip), None)
        return {
            "page": page, "strip": strip, "line": line,
            "y0": round(max(0.0, strip * h - self.overlap), 4),
            "y1": round(min(1.0, (strip + 1) * h + self.overlap), 4),
            "x0": self.x_range[0], "x1": self.x_range[1],
        }


def load_readings(run_dir: Path, sheet: Sheet, *, readers: Optional[List[int]] = None,
                  include_double_read: bool = False) -> Readings:
    """Read every reader's out/*.txt. By default the double-read folder is left out, so each page
    comes from its main reader only."""
    manifest = json.loads((Path(run_dir) / "manifest.json").read_text())
    r = Readings(sheet, strips_per_page=int(manifest.get("strips_per_page", 6)),
                 overlap=float(manifest.get("overlap", 0.03)), x_range=tuple(manifest.get("x_range", (0.0, 1.0))))
    for rd in manifest["readers"]:
        if readers and rd["reader"] not in readers:
            continue
        if rd["double_read"] and not include_double_read and not readers:
            continue
        for f in sorted(Path(rd["folder"], "out").glob("p*.txt")):
            m = STRIP_NAME.search(f.name)
            if m:
                r.add(int(m.group(1)), f.read_text(encoding="utf-8"), strip=int(m.group(2)))
    return r
