#!/usr/bin/env python3
"""Pass #2: extract morpheme/compound drafts from Catawba grammar notes (deterministic)."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Set

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from panel_api.services.catawba_grammar_store import (  # noqa: E402
    PENDING_PATH,
    add_pending_draft,
    load_approved_morphemes,
    load_pending,
    save_pending,
)

STAGING = ROOT / "woccon_language/catawba_staging"
BACKUP_DIR = ROOT / "data/backups"

# Patterns for morpheme mentions in grammar prose
_MORPHEME_PATTERNS = [
    re.compile(r"morpheme\s+([-\w·ʔ]+(?:\s*[/,]\s*[-\w·ʔ]+)?)", re.I),
    re.compile(r"prefix\s+([a-zA-Z·\-ʔ]+)", re.I),
    re.compile(r"suffix\s+([a-zA-Z·\-ʔ]+)", re.I),
    re.compile(r"([a-z]{1,4}-)\s*(?:action|possessive|instrumental)", re.I),
]

# Gloss next to a form: kuni 'good' / kuni means 'good' / -da for first person …
# Placeholders use {form}; compiled in _infer_function after re.escape.
_GLOSS_PATTERN_TEMPLATES = [
    r"{form}\s*['‘’\"]([^'‘’\"]+)['‘’\"]",
    r"{form}\s+means\s+['‘’\"]([^'‘’\"]+)['‘’\"]",
    r"{form}\s+for\s+['‘’\"]?([^.'‘’\";\n]{{2,60}})",
    r"{form}\s*\(([^)]{{2,60}})\)",
]

_JUNK_FORMS = frozenset(
    """
    and the for this that with from also was are has had not see used same word
    form entry bold index is in of to a an or as by on it be can marks means
    following immediately indicating translation version versions sequences
    cannot language increases gloss if then when which what where there their
    these those into onto upon over under about after before between during
    each every other another such only just more most some any all both few
    many much own same than too very will would should could might must
    being been have having does did doing done make made making take took
    give gave show shown use using used appear appears appeared
    """.split()
)

_CONTEXT_CHARS = 420


def _fold_alnum(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def _validate_hit(form: str, haystack: str) -> bool:
    if not form or not haystack:
        return False
    if form.lower() in haystack.lower():
        return True
    return _fold_alnum(form) in _fold_alnum(haystack) if len(_fold_alnum(form)) >= 2 else False


def _window_around(text: str, start: int, end: int, *, radius: int = _CONTEXT_CHARS) -> str:
    lo = max(0, start - radius)
    hi = min(len(text), end + radius)
    chunk = text[lo:hi].strip()
    # Prefer sentence-ish boundaries when cheap.
    if lo > 0:
        for sep in (". ", "; ", "\n"):
            idx = chunk.find(sep)
            if 0 <= idx < 80:
                chunk = chunk[idx + len(sep) :]
                break
    return re.sub(r"\s+", " ", chunk).strip()


def _looks_run_together(s: str) -> bool:
    """True when a lossy PDF text layer glued words (long unbroken alpha runs)."""
    return bool(re.search(r"[A-Za-z]{18,}", s or ""))


def _pick_evidence(
    match_start: int,
    match_end: int,
    note_text: str,
    note_excerpt: str,
    form: str,
) -> str:
    """Prefer a clean scholar excerpt; fall back to note text when OCR-mangled."""
    note_excerpt = (note_excerpt or "").strip()
    note_text = (note_text or "").strip()
    if (
        note_excerpt
        and _validate_hit(form, note_excerpt)
        and not (note_text and _looks_run_together(note_excerpt))
    ):
        return re.sub(r"\s+", " ", note_excerpt)[:800]
    if note_text:
        return _window_around(note_text, match_start, match_end)[:800]
    return re.sub(r"\s+", " ", note_excerpt)[:800] if note_excerpt else ""


def _infer_function(form: str, evidence: str, hit_span: str) -> str:
    """Pull a short gloss/function from the evidence prose when present."""
    if not evidence:
        return hit_span[:200]
    # Escape form for regex; allow optional hyphen variants.
    form_pat = re.escape(form).replace(r"\-", r"[-­]?")
    for tmpl in _GLOSS_PATTERN_TEMPLATES:
        pat = re.compile(tmpl.format(form=form_pat), re.I)
        m = pat.search(evidence)
        if m:
            gloss = re.sub(r"\s+", " ", m.group(1)).strip(" .;,:")
            if 1 < len(gloss) <= 80 and _fold_alnum(gloss) != _fold_alnum(form):
                return gloss
    # Nearby quoted gloss even if not immediately after the form.
    pos = evidence.lower().find(form.lower().strip("-"))
    if pos >= 0:
        window = evidence[max(0, pos - 40) : pos + 120]
        qm = re.search(r"['‘’\"]([^'‘’\"]{2,60})['‘’\"]", window)
        if qm:
            gloss = re.sub(r"\s+", " ", qm.group(1)).strip(" .;,:")
            if _fold_alnum(gloss) != _fold_alnum(form):
                return gloss
    # Fallback: sentence containing the hit.
    for sent in re.split(r"(?<=[.!?])\s+", evidence):
        if _validate_hit(form, sent) and len(sent) > len(form) + 8:
            return sent.strip()[:200]
    return hit_span[:200]


def _affix_type(form: str, hit_span: str) -> str:
    low = hit_span.lower()
    if form.startswith("-") or "suffix" in low:
        return "suffix"
    if form.endswith("-") or "prefix" in low:
        return "prefix"
    return "suffix"


def _bare_form(form: str) -> str:
    """Strip affix hyphens/middots only — keep ʔ (do not treat -aʔ as bare 'a')."""
    return form.strip("-· ").lower()


def _is_junk_form(form: str) -> bool:
    bare = _bare_form(form)
    if len(bare) < 2:
        return True
    if bare in _JUNK_FORMS:
        return True
    if bare.isalpha() and bare in {"suffix", "prefix", "morpheme"}:
        return True
    # Plain English words captured from "prefix indicating …" etc.
    if bare.isalpha() and "-" not in form and "·" not in form and len(bare) > 7:
        return True
    if " " in form.strip("-"):
        return True
    return False


def _looks_like_affix(form: str) -> bool:
    """True for hyphenated affixes or short non-English-looking stems."""
    if "-" in form or form.startswith("-") or form.endswith("-") or "·" in form or "ʔ" in form:
        return True
    bare = _bare_form(form)
    if not bare.isalpha():
        return True
    return 2 <= len(bare) <= 7 and bare.lower() not in _JUNK_FORMS


def extract_morphemes_from_note(
    text: str,
    source_path: str,
    *,
    note_excerpt: str = "",
) -> List[Dict[str, Any]]:
    drafts: List[Dict[str, Any]] = []
    seen_forms: Set[str] = set()
    haystack = text or note_excerpt
    if not haystack.strip():
        return drafts

    for pattern in _MORPHEME_PATTERNS:
        for m in pattern.finditer(haystack):
            form = m.group(1).strip().strip("'\"‘’")
            hit_span = m.group(0)
            if _is_junk_form(form) or not _looks_like_affix(form):
                continue
            if not _validate_hit(form, haystack) and not _validate_hit(form, note_excerpt):
                continue
            key = form.lower()
            if key in seen_forms:
                continue
            seen_forms.add(key)

            evidence = _pick_evidence(m.start(), m.end(), text, note_excerpt, form)
            if not evidence:
                continue
            function = _infer_function(form, evidence, hit_span)
            mtype = _affix_type(form, hit_span)
            drafts.append(
                {
                    "draft_type": "morpheme",
                    "confidence": "note_extracted",
                    "source_path": source_path,
                    "source_excerpt": evidence,
                    "payload": {
                        "form": form,
                        "type": mtype,
                        "function": function,
                        "gloss": function if function != hit_span[:200] else None,
                        "hit_span": hit_span,
                    },
                }
            )
    return drafts


def _approved_forms() -> Set[str]:
    return {
        (m.get("form") or "").strip().lower()
        for m in load_approved_morphemes()
        if (m.get("form") or "").strip()
    }


def extract_from_staging(
    *,
    dry_run: bool = False,
    skip_approved: bool = True,
) -> int:
    pending = load_pending()
    existing_keys = {
        (
            (i.get("payload") or {}).get("form", "").lower(),
            (i.get("source_path") or ""),
            (i.get("source_excerpt") or "")[:80],
        )
        for i in pending.get("items") or []
        if i.get("status") == "pending"
    }
    approved = _approved_forms() if skip_approved else set()
    added = 0
    for path in sorted(STAGING.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        source_path = data.get("source_path") or path.stem
        for note in data.get("grammar_notes") or []:
            text = note.get("text") or ""
            note_excerpt = note.get("source_excerpt") or ""
            if not text.strip() and not note_excerpt.strip():
                continue
            for draft in extract_morphemes_from_note(
                text, source_path, note_excerpt=note_excerpt
            ):
                form = (draft["payload"].get("form") or "").lower()
                if skip_approved and form in approved:
                    continue
                key = (
                    form,
                    draft.get("source_path") or "",
                    (draft.get("source_excerpt") or "")[:80],
                )
                if key in existing_keys:
                    continue
                existing_keys.add(key)
                if dry_run:
                    print(
                        f"  would add {draft['payload']['form']!r} "
                        f"func={draft['payload'].get('function')!r} "
                        f"excerpt={draft['source_excerpt'][:80]!r}"
                    )
                else:
                    add_pending_draft(draft)
                added += 1
    print(f"{'Would add' if dry_run else 'Added'} {added} grammar drafts -> {PENDING_PATH}")
    return added


def _backup_pending() -> Path | None:
    """Copy current pending file before destructive clear. Returns backup path."""
    if not PENDING_PATH.is_file():
        return None
    from datetime import datetime, timezone
    import shutil

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    dest = BACKUP_DIR / f"catawba_grammar_pending_pre_clear_{stamp}.json"
    shutil.copy2(PENDING_PATH, dest)
    return dest


def clear_pending_unreviewed() -> int:
    """Drop status=pending rows only; keep approved/rejected history.

    Always writes a timestamped backup under data/backups/ first.
    """
    backup = _backup_pending()
    if backup:
        print(f"Backed up pending file -> {backup}")
    data = load_pending()
    items = list(data.get("items") or [])
    keep = [i for i in items if i.get("status") != "pending"]
    removed = len(items) - len(keep)
    kept_approved = sum(1 for i in keep if i.get("status") == "approved")
    kept_rejected = sum(1 for i in keep if i.get("status") == "rejected")
    data["items"] = keep
    save_pending(data)
    print(
        f"Cleared {removed} unreviewed pending; "
        f"kept {kept_approved} approved + {kept_rejected} rejected"
    )
    return removed


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument(
        "--clear-pending",
        action="store_true",
        help=(
            "Clear unreviewed pending drafts before extract "
            "(keeps approved/rejected; writes data/backups/ snapshot first)"
        ),
    )
    ap.add_argument(
        "--include-approved-forms",
        action="store_true",
        help="Do not skip forms already in morphemes.json",
    )
    args = ap.parse_args()
    if args.clear_pending and not args.dry_run:
        clear_pending_unreviewed()
    extract_from_staging(
        dry_run=args.dry_run,
        skip_approved=not args.include_approved_forms,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
