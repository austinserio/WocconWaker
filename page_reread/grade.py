"""Calibration gate: is a source's re-reading good enough to trust?

Two independent measures, both required:
* answer key  — forms a person (or a prior page-image check) read off the page; the readers must
  reproduce them (raised marks compared as one class, because sources print several kinds of tick);
* double read — a second reader transcribes some pages blind; marked words must agree.
Thresholds come from the sheet's ``calibration`` block (defaults 95% / 90% / 15 entries).
"""
from __future__ import annotations

import collections
import json
import re
from pathlib import Path
from typing import Dict, List

from .notation import Sheet
from .readings import TOKEN, Readings, load_readings


def load_key(path: Path) -> List[Dict]:
    """Answer key: JSON list of {"page": <pdf page>, "printed": "<form>"}.

    Also accepts the spot-check result format ({"page": "PDF 13 / printed 13", "printed_catawba": ...}).
    """
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    out = []
    for r in rows:
        page = r.get("page")
        if not isinstance(page, int):
            m = re.search(r"PDF (\d+)", str(page)) or re.search(r"(\d+)", str(page))
            page = int(m.group(1)) if m else None
        printed = r.get("printed") or r.get("printed_catawba") or ""
        printed = re.sub(r"\s*\(.*\)$", "", printed).strip()  # drop reviewer comments
        if page and printed:
            out.append({"page": page, "printed": printed})
    return out


def grade_key(readings: Readings, key: List[Dict]) -> Dict:
    s = readings.sheet
    res = collections.Counter()
    misses = []
    for k in key:
        text = "\n".join(readings.text.get(p, "") for p in (k["page"],))
        if not text:
            res["no_output"] += 1
            misses.append({**k, "reader": None, "why": "page not read"})
            continue
        exact_mc = s.markclass(k["printed"]) in s.markclass(text)
        res["exact_markclass"] += exact_mc
        res["exact_strict"] += s.clean(k["printed"]) in s.clean(text)
        words = TOKEN.findall(text)
        res["letters"] += any(s.letters(w) == s.letters(k["printed"]) for w in words) or \
            s.letters(k["printed"]) in s.letters(text)
        if not exact_mc:
            near = next((w for w in words if s.letters(w) == s.letters(k["printed"])), None)
            misses.append({**k, "reader": near, "why": "marks differ" if near else "word not found"})
    n = len(key)
    return {"n": n, **{k: res[k] for k in ("exact_markclass", "exact_strict", "letters", "no_output")}, "misses": misses}


def _marked_tokens(readings: Readings, page: int) -> collections.Counter:
    s = readings.sheet
    toks = TOKEN.findall(readings.text.get(page, ""))
    return collections.Counter(s.markclass(t) for t in toks if s.letters(t) and re.search(r"[^\x00-\x7f]|'", t))


def grade_double_read(main: Readings, second: Readings) -> Dict:
    agree = total = 0
    per_page = {}
    for p in sorted(second.text):
        if p not in main.text:
            continue
        a, b = _marked_tokens(main, p), _marked_tokens(second, p)
        inter = sum((a & b).values())
        tot = max(sum(a.values()), sum(b.values()))
        agree += inter
        total += tot
        per_page[p] = f"{inter}/{tot}"
    return {"agree": agree, "total": total, "rate": (agree / total) if total else None, "per_page": per_page}


def calibrate(run_dir: Path, sheet: Sheet, key_path: Path | None) -> Dict:
    manifest = json.loads((Path(run_dir) / "manifest.json").read_text())
    main = load_readings(run_dir, sheet)
    result: Dict = {"sheet": sheet.id}
    cfg = {"min_key_exact": 0.95, "min_double_read_agreement": 0.90, "min_key_entries": 15, **sheet.calibration}
    reasons = []
    if key_path:
        kg = grade_key(main, load_key(key_path))
        result["key"] = kg
        if kg["n"] < cfg["min_key_entries"]:
            reasons.append(f"answer key has {kg['n']} entries (< {cfg['min_key_entries']})")
        elif kg["exact_markclass"] / kg["n"] < cfg["min_key_exact"]:
            reasons.append(f"answer key {kg['exact_markclass']}/{kg['n']} below {cfg['min_key_exact']:.0%}")
    else:
        reasons.append("no answer key")
    dr = [r["reader"] for r in manifest["readers"] if r["double_read"]]
    if dr:
        second = load_readings(run_dir, sheet, readers=dr)
        d = grade_double_read(main, second)
        result["double_read"] = d
        if d["rate"] is None or d["rate"] < cfg["min_double_read_agreement"]:
            reasons.append(f"double-read agreement {d['rate']} below {cfg['min_double_read_agreement']:.0%}")
    else:
        reasons.append("no double-read pages")
    result["passed"] = not reasons
    result["reasons"] = reasons
    return result
