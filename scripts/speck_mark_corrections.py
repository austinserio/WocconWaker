#!/usr/bin/env python3
"""Correct two systematic reading errors in the staged Speck 1934 entries, per Speck's own key
to symbols (pp. xvi-xviii; page_reread/sheets/speck1934.json "symbol_key"):

  glottal  ''  -> 'ʾ   Speck has no doubled stress mark; the "double tick" is stress + glottal stop.
                        Mechanical: applied to every form that contains ''.
  long     '   -> '·   "The symbol ['·] indicates a long, accented vowel": a stress tick with a dot
                        under it, which readers wrote as a plain tick. Applied only where the
                        entry's own word on the page was found and the local mark detector
                        (page_reread.marks.classify_shape) measures that mark as tick-over-dot.

Dry run by default: writes a report and sample sheets for a person to check, changes nothing.
With --apply: backs up and updates the staging file (and the local panel database if given).

  python scripts/speck_mark_corrections.py --pdf <Speck pdf> --out data/review/speck_corrections_20261223
  python scripts/speck_mark_corrections.py --pdf <Speck pdf> --out <same> --apply --db data/woccon.db
"""
from __future__ import annotations

import argparse
import collections
import json
import random
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import fitz  # noqa: E402
import numpy as np  # noqa: E402

from page_reread.marks import MARK_RE, align_line_indices, classify_shape, line_marks, strip_ink, text_marks  # noqa: E402
from page_reread.notation import load_sheet  # noqa: E402
from page_reread.readings import TOKEN  # noqa: E402
from page_reread.strips import page_strips  # noqa: E402

STAGING = ROOT / "woccon_language/catawba_staging/Catawba Language_Speck-CatawbaTexts-1934.pdf.json"
SESSION = ROOT / "data/page_reread/speck1934_2026-12-20"
RULE_NOTE = {
    "glottal": "'' is stress + glottal stop ('ʾ); Speck 1934 p. xvii",
    "long": "tick over a dot ('·) marks a long, accented vowel (Speck 1934 p. xvi); measured on the page",
}


def session_texts():
    m = json.loads((SESSION / "manifest.json").read_text())
    texts = {}
    for r in m["readers"]:
        if r["double_read"]:
            continue
        for f in (ROOT / r["folder"] / "out").glob("p*.txt"):
            texts[f.stem] = f.read_text(encoding="utf-8")
    return texts


def fix_glottal(form: str) -> str:
    return form.replace("''", "'ʾ")


def _tick_positions(form: str):
    """Positions of plain stress ticks (a ' not part of '', '·, ·' or 'ʾ) in a form."""
    out = []
    for m in MARK_RE.finditer(form):
        if m.group() == "'":
            out.append(m.start())
    return out


class LongVowelChecker:
    """Finds the entry's word on its strip line and asks the detector about each of its ticks."""

    def __init__(self, doc, texts, sheet):
        self.doc, self.texts, self.sheet = doc, texts, sheet
        self.cache = {}

    def _strip(self, page, strip):
        key = (page, strip)
        if key not in self.cache:
            if len(self.cache) > 40:
                self.cache.clear()
            pix = dict(page_strips(self.doc, page - 1, 6, 600))[strip]
            text = self.texts.get(f"p{page:03d}_{strip}")
            pairs = {li: band for band, li in align_line_indices(strip_ink(pix), text)} if text else {}
            gray = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[..., 0]
            self.cache[key] = (strip_ink(pix), gray, text, pairs)
        return self.cache[key]

    def check(self, form: str, loc: dict):
        """Return (new_form or None, reason, crop info)."""
        page, strip, line = loc.get("page"), loc.get("strip"), loc.get("line")
        if page is None or strip is None or line is None:
            return None, "no line location", None
        ink, gray, text, pairs = self._strip(page, strip)
        if not text or line not in pairs:
            return None, "line not paired with the image", None
        raw = text.splitlines()[line]
        y0, y1 = pairs[line]
        groups, _ = line_marks(ink[y0:y1])
        marks = list(MARK_RE.finditer(raw.replace("[cut]", "     ").replace("[?]", "   ")))
        if len(groups) != len(marks):
            return None, "mark count differs on the line", None
        s = self.sheet
        want = s.letters(form)
        toks = [m for m in TOKEN.finditer(raw) if s.letters(m.group()) == want]
        if not toks:
            return None, "word not on the line", None
        tok = toks[0]
        idx = [k for k, m in enumerate(marks) if tok.start() <= m.start() < tok.end()]
        tok_marks = [marks[k].group() for k in idx]
        form_marks = [m.group() for m in MARK_RE.finditer(form)]
        if [m.replace("''", "'ʾ") for m in tok_marks] != [m.replace("''", "'ʾ") for m in form_marks]:
            return None, "stored form's marks differ from the reading", None
        shapes = [classify_shape(groups[k].feats) for k in idx]
        # Position check: readers keep each word roughly above its gloss, so the word's place along
        # the transcribed line should match its marks' place across the image line.
        cols = np.nonzero(ink[y0:y1].any(axis=0))[0]
        if idx and len(cols):
            img_frac = (groups[idx[0]].x0 - cols[0]) / max(1, cols[-1] - cols[0])
            txt = raw.rstrip()
            lead = len(txt) - len(txt.lstrip())
            txt_frac = (tok.start() - lead) / max(1, len(txt) - lead)
            if abs(img_frac - txt_frac) > 0.15:
                return None, "word's place on the line doesn't match the image", None
        new = list(form)
        changed = False
        for (k, tm, sh), fm in zip(zip(idx, tok_marks, shapes), MARK_RE.finditer(form)):
            if tm == "'" and sh == "stack" and fm.group() == "'":
                new[fm.start()] = "'·"  # long, accented vowel
                changed = True
            elif tm == "''" and sh == "stack" and fm.group() in ("'ʾ", "''"):
                # long accented vowel + glottal stop, as in Speck's own example -kəri'·ʾ (p. xvii)
                new[fm.start()] = "'·ʾ"
                new[fm.start() + 1] = ""
                changed = True
        crop = None
        if idx:
            gx0 = min(groups[k].x0 for k in idx)
            gx1 = max(groups[k].x1 for k in idx)
            crop = (gray, y0, y1, gx0, gx1, [groups[k] for k in idx], shapes)
        return ("".join(new) if changed else None), ("restored" if changed else "no tick-over-dot"), crop


def tile(crop, label):
    import PIL.Image as I
    import PIL.ImageDraw as D

    gray, y0, y1, gx0, gx1, groups, shapes = crop
    X0, X1 = max(0, gx0 - 260), min(gray.shape[1], gx1 + 160)
    im = I.fromarray(gray[max(0, y0 - 8):y1 + 8, X0:X1]).convert("RGB")
    dr = D.Draw(im)
    for g, sh in zip(groups, shapes):
        color = (220, 30, 30) if sh == "stack" else (40, 120, 220)
        dr.rectangle([g.x0 - X0 - 3, g.top + 8 - 3, g.x1 - X0 + 3, g.bottom + 8 + 3], outline=color, width=3)
    return label, im


def sheet(tiles, path, cols=4):
    import PIL.Image as I
    import PIL.ImageDraw as D

    if not tiles:
        return
    tw = max(t.width for _, t in tiles)
    th = max(t.height for _, t in tiles) + 26
    rows = (len(tiles) + cols - 1) // cols
    out = I.new("RGB", (cols * (tw + 12) + 12, rows * th + 12), "white")
    dr = D.Draw(out)
    font = None
    for fp in ("/Library/Fonts/Arial Unicode.ttf", "/System/Library/Fonts/Supplemental/Arial Unicode.ttf"):
        if Path(fp).exists():
            import PIL.ImageFont as F
            font = F.truetype(fp, 18)
            break
    for i, (label, t) in enumerate(tiles):
        x, y = 12 + (i % cols) * (tw + 12), 12 + (i // cols) * th
        out.paste(t, (x, y + 22))
        dr.text((x, y + 2), f"{i + 1}. {label}", fill=(0, 0, 0), font=font)
    out.save(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--staging", default=str(STAGING))
    ap.add_argument("--out", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--db", help="local panel sqlite database to update as well (with --apply)")
    ap.add_argument("--samples", type=int, default=24)
    a = ap.parse_args()

    sheet_ = load_sheet("speck1934")
    data = json.loads(Path(a.staging).read_text(encoding="utf-8"))
    entries = data["catawba_entries"]
    checker = LongVowelChecker(fitz.open(a.pdf), session_texts(), sheet_)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    changes, reasons = [], collections.Counter()
    tiles = {"glottal": [], "long": []}
    for i, e in enumerate(entries):
        before = e.get("catawba") or ""
        after = fix_glottal(before)
        rules = ["glottal"] if after != before else []
        loc = e.get("source_image") or {}
        new, reason, crop = checker.check(after, loc)
        reasons[reason] += 1
        if new:
            after, rules = new, rules + ["long"]
        variant_changes = []
        for v in (loc.get("variants") or []):
            vf = fix_glottal(v.get("form") or "")
            if vf != (v.get("form") or ""):
                variant_changes.append({"before": v["form"], "after": vf})
        if rules or variant_changes:
            changes.append({"index": i, "english": e.get("english"), "before": before, "after": after, "rules": rules,
                            "status": (e.get("verification") or {}).get("status"), "page": loc.get("page"),
                            "variants": variant_changes})
            for r in rules:
                if crop is not None:
                    tiles[r].append(tile(crop, f"{before} -> {after}  ({e.get('english', '')})"))
    by_rule = collections.Counter(r for c in changes for r in c["rules"])
    summary = {
        "entries": len(entries), "entries_changed": sum(1 for c in changes if c["rules"]),
        "glottal": by_rule["glottal"], "long": by_rule["long"],
        "variant_forms_changed": sum(len(c["variants"]) for c in changes),
        "long_vowel_check": dict(reasons),
        "by_status": dict(collections.Counter(c["status"] for c in changes if c["rules"])),
    }
    (out / "corrections.json").write_text(json.dumps({"summary": summary, "changes": changes}, indent=1, ensure_ascii=False), encoding="utf-8")
    random.seed(23)
    for r, ts in tiles.items():
        sheet(random.sample(ts, min(a.samples, len(ts))), out / f"sample_{r}.png")
    print(json.dumps(summary, indent=1, ensure_ascii=False))
    print(f"report and sample sheets: {out}")

    if not a.apply:
        print("dry run: nothing changed (use --apply after checking the samples)")
        return
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    backup = ROOT / f"data/backups/speck_staging_before_mark_corrections_{stamp}.json"
    shutil.copyfile(a.staging, backup)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    for c in changes:
        e = entries[c["index"]]
        if c["rules"]:
            e.setdefault("catawba_prev", c["before"])
            e["catawba"] = c["after"]
            e.setdefault("corrections", []).append(
                {"date": today, "from": c["before"], "to": c["after"], "rules": c["rules"],
                 "why": "; ".join(RULE_NOTE[r] for r in c["rules"])})
        for vc, v in zip(c["variants"], [v for v in (e.get("source_image") or {}).get("variants", [])
                                          if fix_glottal(v.get("form") or "") != (v.get("form") or "")]):
            v["form"] = vc["after"]
    Path(a.staging).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"staging updated; backup at {backup}")
    if a.db:
        import sqlite3

        dbb = ROOT / f"data/backups/woccon_before_speck_mark_corrections_{stamp}.db"
        shutil.copyfile(a.db, dbb)
        con = sqlite3.connect(a.db)
        n = 0
        for c in changes:
            if not c["rules"]:
                continue
            cur = con.execute(
                "UPDATE pending_catawba_lexicon SET catawba = ?, catawba_prev = COALESCE(catawba_prev, ?) "
                "WHERE catawba = ? AND english = ?", (c["after"], c["before"], c["before"], c["english"]))
            n += cur.rowcount
        con.commit()
        con.close()
        print(f"panel rows updated: {n}; backup at {dbb}")


if __name__ == "__main__":
    main()
