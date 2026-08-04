#!/usr/bin/env python3
"""Link Catawba staging lexicon to English-Woccon glosses and seed cognate gaps.

Reads extracted Catawba entries from woccon_language/catawba_staging/, matches
them to English-Woccon and rudes_carter_seed rows by normalized gloss, and writes
reviewable link candidates with confidence tags.

    python scripts/link_catawba_lexicon.py
    python scripts/link_catawba_lexicon.py --write-seed   # fill missing catawba_form (certain/probable only)
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from woccon_reconstruction.comparative_utils import DEFAULT_COGNATES, load_cognate_sets  # noqa: E402
from woccon_reconstruction.english_woccon import (  # noqa: E402
    load_english_woccon,
    norm_gloss,
    resolve_english_woccon_path,
)
from woccon_reconstruction.orthography import normalize_for_scoring  # noqa: E402
from woccon_reconstruction.catawba_grammar_loader import compound_components  # noqa: E402
from woccon_reconstruction.catawba_pos import (  # noqa: E402
    demote_confidence_for_pos,
    normalize_pos,
    pick_best_catawba_hit,
    pos_clash,
)

DEFAULT_OUT = ROOT / "data/catawba_link_candidates.json"
DEFAULT_REVIEW = ROOT / "data/catawba_link_review_queue.json"
STAGING_DIR = ROOT / "woccon_language/catawba_staging"
# Minimum folded-form similarity for auto-write. Gloss-only matches below this
# are review-queue only — Appendix 4 "bear"→nī-mēh style collisions fail here.
MIN_FORM_SIM_AUTO = 0.45
MIN_FORM_SIM_REVIEW = 0.25


def fold_form(s: Optional[str]) -> str:
    if not s:
        return ""
    text = unicodedata.normalize("NFD", s)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z]", "", text.lower())


def form_similarity(a: Optional[str], b: Optional[str]) -> float:
    fa, fb = fold_form(a), fold_form(b)
    if not fa or not fb:
        return 0.0
    base = difflib.SequenceMatcher(None, fa, fb).ratio()
    # Compound-aware: compare component heads when inventory knows the surface form.
    for form in (a, b):
        components = compound_components(form)
        if not components:
            continue
        for comp in components:
            cf = fold_form(comp.get("form"))
            if not cf:
                continue
            other = fb if fold_form(form) == fa else fa
            base = max(base, difflib.SequenceMatcher(None, cf, other).ratio())
    return base


def load_catawba_entries(staging_dir: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for path in sorted(staging_dir.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        source = path.stem
        for entry in data.get("catawba_entries") or []:
            catawba = (entry.get("catawba") or "").strip()
            english = (entry.get("english") or "").strip()
            if not catawba or not english:
                continue
            rows.append(
                {
                    "catawba": catawba,
                    "english": english,
                    "pos": entry.get("pos"),
                    "source_file": source,
                    "source_excerpt": entry.get("source_excerpt"),
                    "woccon_cited": entry.get("woccon_cited"),
                }
            )
    return rows


def build_catawba_gloss_index(entries: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    index: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    seen: Set[Tuple[str, str]] = set()
    for entry in entries:
        key = norm_gloss(entry["english"])
        if not key:
            continue
        dedup = (key, normalize_for_scoring(entry["catawba"]))
        if dedup in seen:
            continue
        seen.add(dedup)
        index[key].append(entry)
        if "/" in entry["english"]:
            head = norm_gloss(entry["english"].split("/", 1)[0])
            if head and head != key:
                index[head].append(entry)
    return dict(index)


def _token_overlap(a: str, b: str) -> float:
    ta = set(t for t in a.split() if len(t) > 2)
    tb = set(t for t in b.split() if len(t) > 2)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / max(len(ta), len(tb))


def match_catawba(
    gloss: Optional[str],
    index: Dict[str, List[Dict[str, Any]]],
    *,
    existing_catawba: Optional[str] = None,
    woccon_pos: Optional[str] = None,
) -> Tuple[Optional[Dict[str, Any]], str]:
    key = norm_gloss(gloss)
    if not key:
        return None, "none"

    hits = index.get(key)
    if hits:
        if existing_catawba:
            ex_norm = normalize_for_scoring(existing_catawba)
            for h in hits:
                if normalize_for_scoring(h["catawba"]) == ex_norm:
                    return h, "exact_gloss+scholar_agree"
            best, kind = pick_best_catawba_hit(
                hits, woccon_pos=woccon_pos, existing_catawba=existing_catawba
            )
            return best, "exact_gloss+scholar_conflict"
        best, kind = pick_best_catawba_hit(hits, woccon_pos=woccon_pos)
        return best, kind

    best_entry: Optional[Dict[str, Any]] = None
    best_score = 0.0
    for candidate_key, rows in index.items():
        score = _token_overlap(key, candidate_key)
        if score > best_score:
            best_score = score
            best_entry = rows[0]
    if best_entry and best_score >= 0.5:
        return best_entry, "token_overlap"

    return None, "none"


def confidence_from_match(kind: str, form_sim: float = 0.0) -> str:
    """Gloss match alone is not enough — require form similarity for certain/probable."""
    if kind == "exact_gloss+scholar_agree" and form_sim >= MIN_FORM_SIM_AUTO:
        return "certain"
    if kind == "exact_gloss+scholar_agree":
        return "tentative"  # same gloss, disagreeing forms — review
    if kind == "exact_gloss" and form_sim >= MIN_FORM_SIM_AUTO:
        return "probable"
    if kind == "exact_gloss" and form_sim >= MIN_FORM_SIM_REVIEW:
        return "tentative"
    if kind == "exact_gloss":
        return "gloss_only"  # English match, forms unrelated — do not auto-fill
    if kind == "exact_gloss+scholar_conflict":
        return "tentative"
    if kind == "token_overlap" and form_sim >= MIN_FORM_SIM_AUTO:
        return "tentative"
    if kind == "token_overlap":
        return "gloss_only"
    return "unlinked"


def link_all(
    catawba_index: Dict[str, List[Dict[str, Any]]],
    ew_entries: List[Dict[str, Any]],
    seed_sets: List[Dict[str, Any]],
) -> Dict[str, Any]:
    seed_by_gloss: Dict[str, Dict[str, Any]] = {}
    for row in seed_sets:
        g = norm_gloss(row.get("gloss") or row.get("lawson_gloss"))
        if g:
            seed_by_gloss[g] = row

    ew_links: List[Dict[str, Any]] = []
    for entry in ew_entries:
        gloss = entry.get("english")
        gkey = norm_gloss(gloss)
        woccon_pos = normalize_pos(entry.get("pos"))
        seed_row = seed_by_gloss.get(gkey)
        existing_c = (seed_row or {}).get("catawba_form")
        match, kind = match_catawba(
            gloss, catawba_index, existing_catawba=existing_c, woccon_pos=woccon_pos
        )
        w_form = entry.get("woccon") or (seed_row or {}).get("woccon_reconstituted")
        c_form = (match or {}).get("catawba")
        catawba_pos = normalize_pos((match or {}).get("pos"))
        # Prefer similarity to seed Catawba when we already have a scholar form.
        if existing_c and c_form:
            sim = form_similarity(existing_c, c_form)
        else:
            sim = form_similarity(w_form, c_form)
            if seed_row and seed_row.get("woccon_reconstituted"):
                sim = max(sim, form_similarity(seed_row.get("woccon_reconstituted"), c_form))
        conf = confidence_from_match(kind, sim) if match else "unlinked"
        conf = demote_confidence_for_pos(
            conf,
            woccon_pos=woccon_pos,
            catawba_pos=catawba_pos,
            match_kind=kind,
        )
        ew_links.append(
            {
                "english": gloss,
                "woccon": entry.get("woccon"),
                "woccon_pos": woccon_pos,
                "seed_id": (seed_row or {}).get("id"),
                "existing_catawba": existing_c,
                "catawba_candidate": c_form,
                "catawba_pos": catawba_pos,
                "catawba_source": (match or {}).get("source_file"),
                "match_kind": kind,
                "form_similarity": round(sim, 3),
                "confidence": conf,
                "pos_clash": pos_clash(woccon_pos, catawba_pos) if match else False,
            }
        )

    seed_gaps: List[Dict[str, Any]] = []
    for row in seed_sets:
        if row.get("catawba_form"):
            continue
        gloss = row.get("gloss") or row.get("lawson_gloss")
        match, kind = match_catawba(gloss, catawba_index)
        c_form = (match or {}).get("catawba")
        catawba_pos = normalize_pos((match or {}).get("pos"))
        sim = max(
            form_similarity(row.get("woccon_reconstituted"), c_form),
            form_similarity(row.get("lawson_form"), c_form),
        )
        conf = confidence_from_match(kind, sim) if match else "unlinked"
        seed_gaps.append(
            {
                "seed_id": row.get("id"),
                "gloss": gloss,
                "woccon_reconstituted": row.get("woccon_reconstituted"),
                "lawson_form": row.get("lawson_form"),
                "rudes_appendix": row.get("rudes_appendix"),
                "evidence_tier": row.get("evidence_tier"),
                "catawba_candidate": c_form,
                "catawba_pos": catawba_pos,
                "catawba_source": (match or {}).get("source_file"),
                "match_kind": kind,
                "form_similarity": round(sim, 3),
                "confidence": conf,
            }
        )

    return {
        "version": 1,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "catawba_entry_count": sum(len(v) for v in catawba_index.values()),
        "english_woccon_links": ew_links,
        "seed_gap_links": seed_gaps,
        "summary": {
            "ew_linked": sum(1 for r in ew_links if r["confidence"] not in ("unlinked", "gloss_only")),
            "ew_certain": sum(1 for r in ew_links if r["confidence"] == "certain"),
            "ew_probable": sum(1 for r in ew_links if r["confidence"] == "probable"),
            "ew_gloss_only": sum(1 for r in ew_links if r["confidence"] == "gloss_only"),
            "seed_gaps_total": len(seed_gaps),
            "seed_gaps_filled_candidate": sum(
                1 for r in seed_gaps if r["confidence"] not in ("unlinked", "gloss_only")
            ),
            "seed_gaps_certain_probable": sum(
                1 for r in seed_gaps if r["confidence"] in ("certain", "probable")
            ),
            "seed_gaps_gloss_only": sum(1 for r in seed_gaps if r["confidence"] == "gloss_only"),
        },
    }


def clean_catawba_form(form: Optional[str]) -> str:
    if not form:
        return ""
    text = form.strip()
    text = re.sub(r"[\s'\"`'\u2018\u2019\u201c\u201d]+$", "", text)
    text = re.sub(r"^[\s'\"`'\u2018\u2019\u201c\u201d]+", "", text)
    return text.strip()


def should_write_seed_gap(gap: Dict[str, Any], row: Dict[str, Any]) -> bool:
    """Conservative: Rudes left many C slots empty intentionally.

    Appendix 4 is PS-only by definition (no Catawba cognate in Rudes). Gloss-only
    matches there are almost always English collisions (bear→nī-mēh), not cognates.
    Auto-write only when form similarity clears the bar AND confidence is probable+.
    """
    if gap.get("confidence") not in ("certain", "probable"):
        return False
    if gap.get("match_kind") == "exact_gloss+scholar_conflict":
        return False
    if (gap.get("form_similarity") or 0) < MIN_FORM_SIM_AUTO:
        return False
    # Appendix 2: Rudes often left C empty for linguistic reasons (e.g. seven).
    if row.get("rudes_appendix") == 2:
        return False
    src = gap.get("catawba_source") or ""
    if "Gatschet" in src:
        return False
    # App 4 auto-fill only for high form similarity (Carter-style yamusi ~ yíku).
    if row.get("rudes_appendix") == 4:
        return (gap.get("form_similarity") or 0) >= 0.4
    return True


def write_seed_updates(seed_path: Path, seed_gaps: List[Dict[str, Any]]) -> int:
    envelope = json.loads(seed_path.read_text(encoding="utf-8"))
    sets = envelope.get("sets") or []
    by_id = {r["id"]: r for r in sets}
    updated = 0
    for gap in seed_gaps:
        sid = gap.get("seed_id")
        cand = clean_catawba_form(gap.get("catawba_candidate"))
        if not sid or not cand or sid not in by_id:
            continue
        row = by_id[sid]
        if row.get("catawba_form"):
            continue
        if not should_write_seed_gap(gap, row):
            continue
        row["catawba_form"] = cand
        notes = row.get("notes") or ""
        tag = f"Linked from {gap.get('catawba_source')} ({gap.get('confidence')})"
        row["notes"] = f"{notes}; {tag}".strip("; ")
        updated += 1
    if updated:
        envelope["sets"] = sets
        envelope["catawba_link_updated_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        seed_path.write_text(json.dumps(envelope, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return updated


def recommended_action(row: Dict[str, Any]) -> str:
    """UI hint for reviewer — never auto-applies."""
    conf = (row.get("confidence") or "").lower()
    if conf == "gloss_only" or row.get("pos_clash"):
        return "reject"
    if "scholar_conflict" in (row.get("match_kind") or ""):
        return "alias"
    if conf in ("certain", "probable") and (row.get("form_similarity") or 0) >= MIN_FORM_SIM_AUTO:
        return "approve"
    if conf == "tentative":
        return "review"
    return "review"


def _dedupe_queue_rows(rows: List[Dict[str, Any]], key_fn) -> List[Dict[str, Any]]:
    seen: Set[str] = set()
    out: List[Dict[str, Any]] = []
    for row in rows:
        key = key_fn(row)
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


def build_review_queue(report: Dict[str, Any]) -> Dict[str, Any]:
    """Ranked queue for human approval — exclude pure gloss collisions by default."""
    seed_items = []
    for g in report.get("seed_gap_links") or []:
        if g.get("confidence") in ("unlinked",):
            continue
        seed_items.append(
            {
                **g,
                "priority": (
                    0
                    if g.get("confidence") in ("certain", "probable")
                    else 1
                    if g.get("confidence") == "tentative"
                    else 2
                ),
                "action": "approve_or_reject_seed_fill",
                "recommended_action": recommended_action(g),
            }
        )
    seed_items.sort(key=lambda r: (r["priority"], -(r.get("form_similarity") or 0)))

    # Cross-check: existing seed C vs lexicon C for same gloss (scholar agreement).
    cross = []
    for r in report.get("english_woccon_links") or []:
        if not r.get("seed_id") or not r.get("existing_catawba") or not r.get("catawba_candidate"):
            continue
        if r.get("confidence") in ("certain", "probable", "tentative"):
            cross.append(
                {
                    **r,
                    "priority": 0 if r.get("confidence") == "certain" else 1,
                    "action": "confirm_independent_attestation",
                    "recommended_action": recommended_action(r),
                }
            )
    cross = _dedupe_queue_rows(
        cross,
        lambda r: r.get("seed_id")
        or f"{r.get('english')}|{r.get('catawba_candidate')}|{norm_gloss(r.get('woccon'))}",
    )
    cross.sort(key=lambda r: (r["priority"], -(r.get("form_similarity") or 0)))

    # New gloss-only EW matches with decent form similarity — Tier-2 coinage fuel.
    new_gloss = []
    for r in report.get("english_woccon_links") or []:
        if r.get("seed_id"):
            continue
        if r.get("confidence") not in ("probable", "tentative"):
            continue
        if (r.get("form_similarity") or 0) < MIN_FORM_SIM_REVIEW:
            continue
        new_gloss.append(
            {
                **r,
                "priority": 1,
                "action": "review_for_new_cognate_set",
                "recommended_action": recommended_action(r),
            }
        )
    new_gloss.sort(key=lambda r: -(r.get("form_similarity") or 0))

    return {
        "version": 1,
        "generated_at": report.get("generated_at"),
        "instructions": (
            "Approve seed fills only when Woccon and Catawba forms look cognate, "
            "not merely when English glosses match. App. 4 gaps are PS-only in Rudes — "
            "treat gloss_only rows as collisions. Prefer Speck/Lieber over Gatschet OCR."
        ),
        "seed_gap_queue": seed_items,
        "scholar_crosscheck_queue": cross,
        "new_cognate_candidates": new_gloss[:50],
        "counts": {
            "seed_gap_queue": len(seed_items),
            "scholar_crosscheck": len(cross),
            "new_cognate_candidates": len(new_gloss),
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--staging", type=Path, default=STAGING_DIR)
    ap.add_argument("--seed", type=Path, default=DEFAULT_COGNATES)
    ap.add_argument("--english-woccon", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--review-out", type=Path, default=DEFAULT_REVIEW)
    ap.add_argument("--write-seed", action="store_true", help="Fill missing catawba_form on seed (certain/probable + form sim only)")
    args = ap.parse_args()

    if not args.staging.is_dir():
        print(f"ERROR: no catawba staging at {args.staging}", file=sys.stderr)
        return 1

    catawba_entries = load_catawba_entries(args.staging)
    catawba_index = build_catawba_gloss_index(catawba_entries)
    ew_entries = load_english_woccon(resolve_english_woccon_path(args.english_woccon))
    seed_sets = load_cognate_sets(args.seed)

    report = link_all(catawba_index, ew_entries, seed_sets)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    review = build_review_queue(report)
    args.review_out.write_text(json.dumps(review, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    s = report["summary"]
    print(f"Wrote {args.out}")
    print(f"Wrote {args.review_out}")
    print(
        f"Catawba entries indexed: {report['catawba_entry_count']} unique gloss keys: {len(catawba_index)}"
    )
    print(
        f"English-Woccon links (form-gated): {s['ew_linked']}/{len(report['english_woccon_links'])} "
        f"(certain={s['ew_certain']} probable={s['ew_probable']} gloss_only={s['ew_gloss_only']})"
    )
    print(
        f"Seed gaps: {s['seed_gaps_total']} missing catawba; "
        f"form-ok={s['seed_gaps_filled_candidate']} certain/probable={s['seed_gaps_certain_probable']} "
        f"gloss_only={s['seed_gaps_gloss_only']}"
    )
    print(
        f"Review queue: seed={review['counts']['seed_gap_queue']} "
        f"crosscheck={review['counts']['scholar_crosscheck']} "
        f"new_cognates={review['counts']['new_cognate_candidates']}"
    )

    if args.write_seed:
        n = write_seed_updates(args.seed, report["seed_gap_links"])
        print(f"Updated {n} seed rows with linked catawba_form")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
