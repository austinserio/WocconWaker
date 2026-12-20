#!/usr/bin/env python3
"""Import Phase 3 Qwen unique grammar/pronunciation notes into Pending Rules.

Reads focused extracts under woccon_language/drive_staging_qwen_validate/,
dedupes against Opus baseline staging (drive_staging_local / drive_staging),
skips known paraphrase clusters, and inserts PendingRule rows for review.

Content prefixes ([Phase3 Qwen] / [Phase3 Qwen gem]) are off by default;
pass --tag-prefix to restore them. Does NOT import lexicon or cultural notes.
Does NOT touch Catawba pending.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from difflib import SequenceMatcher

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

QWEN_ROOT = ROOT / "woccon_language" / "drive_staging_qwen_validate"
OPUS_DIRS = [
    ROOT / "woccon_language" / "drive_staging_local",
    ROOT / "woccon_language" / "drive_staging",
]
FOCUS_DIRS = ("grammar_pron_guide", "carter1980", "woccon_by_carter", "rudes")
SKIP_NAMES = frozenset({"manifest.json", "sync_state.json"})
NEAR_DUP_RATIO = 0.85
GEM_PREFIX = "[Phase3 Qwen gem] "
REST_PREFIX = "[Phase3 Qwen] "
QUEUE_OUT = ROOT / "data" / "phase3_qwen_pending_rules_queue.json"

# Map qwen basename stems → Opus staging basename stems / title fragments for SourceDocument.
DOC_MATCHERS: Dict[str, Tuple[str, ...]] = {
    "pronunciation guide": (
        "Work In Progress- Woccon Grammar_Pronunciation Guide",
        "Pronunciation Guide",
    ),
    "carter-wocconlanguagenorth-1980": (
        "Articles_Carter-WocconLanguageNorth-1980",
        "Carter-WocconLanguageNorth-1980",
    ),
    "woccon by carter": (
        "Articles_Woccon by Carter",
        "Woccon by Carter",
    ),
    "rudes-universalversusparticular-1985": (
        "Articles_Rudes-UniversalversusParticular-1985",
        "Rudes-UniversalversusParticular-1985",
    ),
}


@dataclass
class Candidate:
    family: str
    focus: str
    source_file: str
    category: str  # grammar | pronunciation
    text: str
    note: dict
    is_gem: bool = False
    gem_reason: str = ""
    skip_reason: str = ""
    tagged_content: str = ""
    doc_key: str = ""


@dataclass
class ImportSummary:
    scanned: int = 0
    gems_imported: int = 0
    rest_imported: int = 0
    skipped_near_dup: int = 0
    skipped_paraphrase_cluster: int = 0
    skipped_bad_claim: int = 0
    skipped_empty: int = 0
    skipped_already_imported: int = 0
    skipped_internal_dup: int = 0
    destinations: Dict[str, int] = field(default_factory=dict)
    by_family: Dict[str, Dict[str, int]] = field(default_factory=dict)
    document_ids: Dict[str, str] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)


def _load_dotenv() -> None:
    env_path = ROOT / ".env"
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def fold(text: str) -> str:
    t = (text or "").lower()
    t = re.sub(r"\[phase3 qwen(?: gem)?\]\s*", "", t)
    t = re.sub(r"[^\w\s]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def note_text(note: Any) -> str:
    if isinstance(note, dict):
        return (note.get("text") or note.get("content") or "").strip()
    return str(note).strip()


def similarity(a: str, b: str) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def is_near_dup(
    text: str,
    corpus: Sequence[str],
    threshold: float = NEAR_DUP_RATIO,
    *,
    min_contain_len: int = 40,
) -> bool:
    folded = fold(text)
    if not folded:
        return False
    for other in corpus:
        o = fold(other)
        if not o:
            continue
        # Containment only when the shorter side is substantive (avoid short-token traps)
        shorter, longer = (folded, o) if len(folded) <= len(o) else (o, folded)
        if len(shorter) >= min_contain_len and shorter in longer:
            return True
        if similarity(folded, o) >= threshold:
            return True
    return False


def family_of(rel: Path) -> str:
    parts = rel.parts
    return parts[0] if parts else "unknown"


def focus_of(rel: Path) -> str:
    parts = rel.parts
    return parts[1] if len(parts) > 1 else "unknown"


def doc_key_for(path: Path, data: dict) -> str:
    source_path = (data.get("source_path") or "").strip()
    name = Path(source_path).name if source_path else path.name
    name = re.sub(r"\.pdf$", "", name, flags=re.I)
    name = re.sub(r"\.json$", "", name, flags=re.I)
    key = name.lower().replace("_", " ").strip()
    if "pronunciation guide" in key or key.endswith("pronunciation guide"):
        return "pronunciation guide"
    if "carter-wocconlanguagenorth-1980" in key.replace(" ", "-") or "carter-woccon" in key.replace(" ", "-"):
        return "carter-wocconlanguagenorth-1980"
    if "woccon by carter" in key:
        return "woccon by carter"
    if "rudes-universalversusparticular-1985" in key.replace(" ", "-"):
        return "rudes-universalversusparticular-1985"
    return key


def is_bad_lost_initial_w(text: str) -> bool:
    t = fold(text)
    # Distrust PDF claim that Woccon lost initial w (Ofo/Biloxi change).
    if "lost" in t and "initial" in t and re.search(r"\bw\b", t):
        return True
    if "loss of initial" in t and re.search(r"\bw\b", t):
        return True
    if "dropped initial" in t and re.search(r"\bw\b", t):
        return True
    return False


def is_paraphrase_cluster(text: str, family: str, category: str) -> bool:
    """Known Phase-3 paraphrase noise unless classified as a gem."""
    t = fold(text)
    # r ~ n correspondence expansions
    if re.search(r"\br\b.*\bn\b|\bn\b.*\br\b", t) and (
        "correspond" in t or "cognate" in t or "catawba" in t or "nasal" in t
    ):
        if "ink" not in t and "fill" not in t and "ynpyupseunne" not in t:
            # allow if clearly about trill product note? still skip for Carter/Woccon-by-Carter
            if family in ("carter1980", "woccon_by_carter"):
                if "r" in t and "n" in t and ("woccon" in t and "catawba" in t):
                    return True
    if "[r]" in text.lower() and "[n]" in text.lower() and family in ("carter1980", "woccon_by_carter"):
        return True
    if re.search(r"\br\b\s*[↔~≈]\s*n|\bn\b\s*[↔~≈]\s*r", text.lower()):
        if family in ("carter1980", "woccon_by_carter"):
            return True
    # mn → m
    if "mn" in t and ("cluster" in t or "simplif" in t or "drop" in t or "→" in text or "->" in text):
        if family in ("carter1980", "woccon_by_carter"):
            return True
    # Lawson y/j open question
    if ("lawson" in t or "orthograph" in t) and re.search(r"\by\b", t) and re.search(r"\bj\b", t):
        if "open question" in t or "interpreted" in t or "palatal approximant" in t:
            # keep Yicau correction via gem classifier; this catches generic y/j notes
            if "yicau" not in t and "zicau" not in t and "ticau" not in t:
                return True
    # generic *y / Table 2 dumps / Macro-Siouan *y reflex tables
    if "table 2" in t and ("correspond" in t or "consonant" in t or "*y" in text.lower() or " proto" in t):
        if "vowel" not in t and "unreliab" not in t and "inconsistent" not in t and "less consistent" not in t:
            return True
    if re.search(r"\*\s*y\b|\*y\b|\[\s*\*?\s*y\s*\]", text.lower()) and (
        "correspond" in t or "reflex" in t or "macro" in t
    ):
        if family in ("carter1980", "woccon_by_carter") and "yicau" not in t:
            return True
    if family in ("carter1980", "woccon_by_carter") and "macro" in t and "siouan" in t and "reflex" in t:
        if not (("wa-" in text.lower() or "[wa" in text.lower()) and ("ma-" in text.lower() or "[ma" in text.lower())):
            return True
    # numeral grammar churn from Carter / Woccon-by-Carter
    if family in ("carter1980", "woccon_by_carter") and category == "grammar":
        if any(
            k in t
            for k in (
                "numeral",
                "number system",
                "quinary",
                "decimal",
                "eleven",
                "seven",
                "eight",
                "nine",
                "ten +",
                "additive",
                "subtractive",
                "two",
                "three",
            )
        ) and any(k in t for k in ("reconstruct", "proto", "cognate", "siouan", "catawba", "formation")):
            return True
    return False


def classify_gem(text: str, family: str, category: str, focus: str) -> Tuple[bool, str]:
    t = fold(text)
    raw = text.lower()

    # Pron Guide: all notes from that family are priority gems
    if family == "grammar_pron_guide":
        return True, "pron_guide"

    # Carter source-critical pronunciation (and related)
    if family == "carter1980":
        if "ink" in t and ("fill" in t or "filled" in t or "typeface" in t or "1709" in t):
            return True, "carter_ink_fill"
        if "ynpyupseunne" in t or (
            "inverted" in t and "wood" in t and re.search(r"\bu\b", t) and "ynp" in t.replace(" ", "")
        ):
            return True, "carter_ynpyupseunne"
        if "yicau" in t and (
            "old woman" in t or "zicau" in t or "ticau" in t or "misprint" in t or "error" in t or "wrong" in t
        ):
            return True, "carter_yicau"
        # Optional gem: pi~wi 'ten' as phonological/orthographic alternation (not numeral-compound churn)
        if category == "pronunciation" and (
            re.search(r"\[?\s*pi\s*[~≈↔/]\s*wi\s*\]?", raw)
            or ("alternation" in t and "ten" in t and ("pi" in t and "wi" in t))
            or ("winnop" in t and "pea" in t and "ten" in t)
        ):
            return True, "carter_pi_wi_ten"
        if ("vowel" in t and ("unreliab" in t or "inconsistent" in t or "less consistent" in t)) or (
            "table 2" in t and "consonant" in t and ("vowel" in t)
        ):
            return True, "carter_vowels_unreliable"

    # Rudes reconstruction gems — concrete *sakuwĩ reduction chain / subtractive eight
    if family == "rudes":
        has_saku_form = any(
            k in raw
            for k in (
                "sakuwĩ",
                "sakuwi",
                "*saku",
                "wasignúre",
                "wasignure",
                "wasakumĩre",
                "wasakumire",
                "wasagmũre",
                "wasagmure",
                "*wa-saku",
            )
        )
        has_chain = (
            "reduction" in t
            or "wasign" in t
            or raw.count(">") >= 2
            or ("chain" in t and "seven" in t)
        )
        if has_saku_form and has_chain:
            # Dedicated reduction / chain notes only (skip decimal-system digressions)
            if (
                category == "pronunciation"
                or "reduction" in t
                or raw.count(">") >= 2
                or "wasignúre" in raw
                or "wasignure" in t
            ) and not ("quinary" in t and "decimal" in t and "reduction" not in t):
                return True, "rudes_sakuwi_seven"
        if ("subtractive" in t and ("eight" in t or "nupsau" in t)) or (
            "nupsau" in t and ("eight" in t or "dawasa" in t or "dâwasa" in raw)
        ):
            return True, "rudes_subtractive_eight"

    # Woccon-by-Carter: Macro-Siouan wa-/ma- vs PNC hu- aside only (not generic Macro-Siouan *y)
    if family == "woccon_by_carter":
        if is_bad_lost_initial_w(text):
            return False, ""
        has_wa_ma = ("wa-" in raw or "[wa" in raw) and ("ma-" in raw or "[ma" in raw)
        has_hu = "hu-" in raw or "[hu" in raw
        if has_wa_ma and (has_hu or "caddoan" in t or "pnc" in t):
            return True, "wbc_macro_siouan_wa_ma"
        if "wattapi" in t and ("wawawa" in t or has_hu):
            return True, "wbc_macro_siouan_wa_ma"

    return False, ""


def iter_qwen_files() -> Iterable[Path]:
    for family in FOCUS_DIRS:
        base = QWEN_ROOT / family
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.json")):
            if path.name in SKIP_NAMES:
                continue
            yield path


def load_opus_corpus() -> List[str]:
    texts: List[str] = []
    seen_files: set[str] = set()
    for opus_dir in OPUS_DIRS:
        if not opus_dir.is_dir():
            continue
        for path in sorted(opus_dir.glob("*.json")):
            if path.name in SKIP_NAMES:
                continue
            # Prefer first occurrence (local over drive_staging)
            key = path.name.lower()
            if key in seen_files:
                continue
            # Only baseline files for our four sources
            stem = path.stem.lower()
            if not any(
                frag in stem
                for frag in (
                    "carter-woccon",
                    "woccon by carter",
                    "rudes-universal",
                    "pronunciation guide",
                )
            ):
                continue
            seen_files.add(key)
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            for key_notes in ("grammar_notes", "pronunciation_notes"):
                for note in data.get(key_notes) or []:
                    t = note_text(note)
                    if t:
                        texts.append(t)
    return texts


def collect_candidates() -> List[Candidate]:
    out: List[Candidate] = []
    for path in iter_qwen_files():
        rel = path.relative_to(QWEN_ROOT)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        lang = data.get("content_language") or "woccon"
        if lang != "woccon":
            continue
        family = family_of(rel)
        focus = focus_of(rel)
        dkey = doc_key_for(path, data)
        for category, field_name in (("grammar", "grammar_notes"), ("pronunciation", "pronunciation_notes")):
            for note in data.get(field_name) or []:
                text = note_text(note)
                gem, reason = classify_gem(text, family, category, focus) if text else (False, "")
                out.append(
                    Candidate(
                        family=family,
                        focus=focus,
                        source_file=str(rel.as_posix()),
                        category=category,
                        text=text,
                        note=note if isinstance(note, dict) else {"text": text},
                        is_gem=gem,
                        gem_reason=reason,
                        doc_key=dkey,
                    )
                )
    return out


def filter_candidates(
    cands: List[Candidate],
    opus: Sequence[str],
    *,
    tag_prefix: bool = False,
) -> Tuple[List[Candidate], ImportSummary]:
    summary = ImportSummary(scanned=len(cands))
    kept: List[Candidate] = []
    kept_texts: List[str] = []
    seen_gem_reasons: set[str] = set()

    # Prefer gems when resolving internal near-dups: process gems first; longer first within gems.
    # For *sakuwĩ, prefer the pronunciation reduction-chain note over long grammar digressions.
    ordered = sorted(
        cands,
        key=lambda c: (
            0 if c.is_gem else 1,
            0 if (c.gem_reason == "rudes_sakuwi_seven" and c.category == "pronunciation") else 1,
            -len(c.text or ""),
            c.family,
            c.source_file,
            c.category,
        ),
    )

    for c in ordered:
        if not c.text:
            c.skip_reason = "empty"
            summary.skipped_empty += 1
            continue
        if is_bad_lost_initial_w(c.text):
            c.skip_reason = "bad_lost_initial_w"
            summary.skipped_bad_claim += 1
            continue
        if not c.is_gem and is_paraphrase_cluster(c.text, c.family, c.category):
            c.skip_reason = "paraphrase_cluster"
            summary.skipped_paraphrase_cluster += 1
            continue
        # Gems: similarity-only vs Opus (allow expanded Pron Guide notes that contain short Opus stubs)
        if c.is_gem:
            if is_near_dup(c.text, opus, threshold=NEAR_DUP_RATIO, min_contain_len=10**9):
                c.skip_reason = "near_dup_opus"
                summary.skipped_near_dup += 1
                continue
            # One row per gem reason except Pron Guide (all 9 are distinct claims)
            if c.gem_reason and c.gem_reason != "pron_guide":
                if c.gem_reason in seen_gem_reasons:
                    c.skip_reason = "internal_dup"
                    summary.skipped_internal_dup += 1
                    continue
                seen_gem_reasons.add(c.gem_reason)
        elif is_near_dup(c.text, opus):
            c.skip_reason = "near_dup_opus"
            summary.skipped_near_dup += 1
            continue
        # Slightly looser internal dedupe (same Qwen pass, .json vs .pdf.json)
        if is_near_dup(c.text, kept_texts, threshold=0.78):
            c.skip_reason = "internal_dup"
            summary.skipped_internal_dup += 1
            continue
        if tag_prefix:
            prefix = GEM_PREFIX if c.is_gem else REST_PREFIX
            c.tagged_content = prefix + c.text
        else:
            c.tagged_content = c.text
        kept.append(c)
        kept_texts.append(c.text)
    return kept, summary


def resolve_source_document(db, doc_key: str, opus_rel_hint: Optional[str] = None):
    """Find or create a woccon SourceDocument for this article."""
    from content_language import WOCCON, allows_woccon_rules
    from panel_api.db import SourceDocument
    from panel_api.services.staging_sync import _ensure_staging_document

    matchers = DOC_MATCHERS.get(doc_key, (doc_key,))
    # Prefer docs with staging_path already set
    docs = db.query(SourceDocument).all()
    scored: List[Tuple[int, Any]] = []
    for doc in docs:
        lang = getattr(doc, "content_language", None) or WOCCON
        if not allows_woccon_rules(lang):
            continue
        hay = " ".join(
            filter(
                None,
                [
                    doc.title or "",
                    doc.staging_path or "",
                    doc.short_title or "",
                ],
            )
        ).lower()
        score = 0
        for m in matchers:
            ml = m.lower()
            if ml in hay:
                score += 10
            if doc.staging_path and Path(doc.staging_path).name.lower().startswith(Path(m).name.lower()):
                score += 5
            if (doc.title or "").lower() == Path(m).stem.lower().replace("_", " "):
                score += 3
        if doc.staging_path:
            score += 1
        if score:
            scored.append((score, doc))
    if scored:
        scored.sort(key=lambda x: (-x[0], 0 if x[1].staging_path else 1))
        return scored[0][1], False

    # Create from Opus staging file if present
    for opus_dir in OPUS_DIRS:
        for m in matchers:
            for candidate in (
                opus_dir / f"{m}.json",
                opus_dir / f"{m}.pdf.json",
                opus_dir / Path(m).name,
            ):
                if not candidate.is_file():
                    # try glob
                    continue
                data = json.loads(candidate.read_text(encoding="utf-8"))
                rel = str(candidate.relative_to(ROOT).as_posix()) if candidate.is_absolute() else str(candidate)
                # staging_sync expects path relative as stored — use posix from repo root
                try:
                    relpath = str(candidate.resolve().relative_to(ROOT).as_posix())
                except ValueError:
                    relpath = str(candidate.as_posix())
                doc, created = _ensure_staging_document(db, relpath, data, WOCCON)
                return doc, created

        # glob fallback
        for m in matchers:
            stem = Path(m).name
            hits = list(opus_dir.glob(f"{stem}*.json"))
            hits = [h for h in hits if h.name not in SKIP_NAMES]
            if hits:
                candidate = sorted(hits, key=lambda p: (".pdf.json" in p.name, len(p.name)))[0]
                data = json.loads(candidate.read_text(encoding="utf-8"))
                relpath = str(candidate.resolve().relative_to(ROOT).as_posix())
                doc, created = _ensure_staging_document(db, relpath, data, WOCCON)
                return doc, created

    return None, False


def already_imported(db, tagged_content: str, category: str) -> bool:
    from panel_api.db import PendingRule

    folded = fold(tagged_content)
    for row in (
        db.query(PendingRule)
        .filter(PendingRule.category == category, PendingRule.status.in_(["pending", "modified"]))
        .all()
    ):
        if fold(row.content) == folded:
            return True
        if "[phase3 qwen" in (row.content or "").lower() and fold(row.content) == folded:
            return True
    return False


def insert_candidates(db, kept: List[Candidate], summary: ImportSummary, *, dry_run: bool) -> List[dict]:
    from content_language import allows_woccon_rules
    from panel_api.db import PendingRule
    from panel_api.services.duplicates import find_rule_duplicate
    from panel_api.services.rule_classifier import apply_classification_to_rule

    queue_rows: List[dict] = []
    doc_cache: Dict[str, Any] = {}

    for c in kept:
        if c.doc_key not in doc_cache:
            doc, created = resolve_source_document(db, c.doc_key)
            doc_cache[c.doc_key] = doc
            if doc is None:
                summary.errors.append(f"No SourceDocument for {c.doc_key} ({c.source_file})")
                continue
            if created:
                summary.document_ids[c.doc_key] = f"{doc.id}:created"
            else:
                summary.document_ids[c.doc_key] = doc.id
        doc = doc_cache[c.doc_key]
        if doc is None:
            continue
        lang = getattr(doc, "content_language", None) or "woccon"
        if not allows_woccon_rules(lang):
            summary.errors.append(f"Refusing non-woccon doc {doc.id} lang={lang} for {c.source_file}")
            continue

        if already_imported(db, c.tagged_content, c.category):
            c.skip_reason = "already_imported"
            summary.skipped_already_imported += 1
            continue

        dest = f"Pending Rules ({c.category})"
        summary.destinations[dest] = summary.destinations.get(dest, 0) + 1
        fam_bucket = summary.by_family.setdefault(c.family, {"gems": 0, "rest": 0})
        if c.is_gem:
            summary.gems_imported += 1
            fam_bucket["gems"] += 1
        else:
            summary.rest_imported += 1
            fam_bucket["rest"] += 1

        queue_rows.append(
            {
                "family": c.family,
                "focus": c.focus,
                "source_file": c.source_file,
                "category": c.category,
                "is_gem": c.is_gem,
                "gem_reason": c.gem_reason,
                "destination": dest,
                "source_document_id": doc.id,
                "source_document_title": doc.title,
                "content": c.tagged_content,
                "source_page": c.note.get("source_page") if isinstance(c.note, dict) else None,
                "source_excerpt": c.note.get("source_excerpt") if isinstance(c.note, dict) else None,
            }
        )

        if dry_run:
            continue

        dup_id, dup_score, _ = find_rule_duplicate(db, c.category, c.tagged_content)
        row = PendingRule(
            source_document_id=doc.id,
            category=c.category,
            content=c.tagged_content,
            source_url=doc.source_url,
            status="pending",
            duplicate_of_id=dup_id,
            duplicate_score=dup_score,
            source_page=c.note.get("source_page") if isinstance(c.note, dict) else None,
            source_page_end=c.note.get("source_page_end") if isinstance(c.note, dict) else None,
            source_excerpt=c.note.get("source_excerpt") if isinstance(c.note, dict) else None,
            source_chunk_index=c.note.get("source_chunk_index") if isinstance(c.note, dict) else None,
            provenance_status=c.note.get("provenance_status") if isinstance(c.note, dict) else None,
            reviewer_notes=f"phase3_qwen family={c.family} focus={c.focus}"
            + (f" gem={c.gem_reason}" if c.is_gem else ""),
        )
        apply_classification_to_rule(
            row,
            c.category,
            c.text,
            grammar_lineage=c.note.get("grammar_lineage") if isinstance(c.note, dict) else None,
        )
        db.add(row)

    return queue_rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Filter and write queue JSON only")
    parser.add_argument("--queue-out", type=Path, default=QUEUE_OUT)
    parser.add_argument(
        "--tag-prefix",
        action="store_true",
        help="Prefix content with [Phase3 Qwen] / [Phase3 Qwen gem] (off by default)",
    )
    args = parser.parse_args()

    _load_dotenv()
    opus = load_opus_corpus()
    cands = collect_candidates()
    kept, summary = filter_candidates(cands, opus, tag_prefix=args.tag_prefix)

    print(f"Scanned {summary.scanned} notes; Opus baseline texts: {len(opus)}")
    print(
        f"After filter: keep={len(kept)} "
        f"near_dup={summary.skipped_near_dup} "
        f"paraphrase={summary.skipped_paraphrase_cluster} "
        f"bad_claim={summary.skipped_bad_claim} "
        f"internal_dup={summary.skipped_internal_dup} "
        f"empty={summary.skipped_empty}"
    )

    db = None
    queue_rows: List[dict] = []
    try:
        from panel_api.db import get_session_factory, init_db

        init_db()
        db = get_session_factory()()
        queue_rows = insert_candidates(db, kept, summary, dry_run=args.dry_run)
        if not args.dry_run:
            db.commit()
    except Exception as e:
        summary.errors.append(str(e))
        if db is not None:
            db.rollback()
        # Still write queue for offline apply
        queue_rows = [
            {
                "family": c.family,
                "focus": c.focus,
                "source_file": c.source_file,
                "category": c.category,
                "is_gem": c.is_gem,
                "gem_reason": c.gem_reason,
                "destination": f"Pending Rules ({c.category})",
                "content": c.tagged_content,
            }
            for c in kept
            if c.tagged_content
        ]
        print(f"DB import failed ({e}); wrote queue JSON only.", file=sys.stderr)
    finally:
        if db is not None:
            db.close()

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dry_run": args.dry_run,
        "summary": asdict(summary),
        "items": queue_rows,
    }
    args.queue_out.parent.mkdir(parents=True, exist_ok=True)
    args.queue_out.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print("---")
    print(f"gems_imported:  {summary.gems_imported}")
    print(f"rest_imported:  {summary.rest_imported}")
    print(f"skipped_near_dup: {summary.skipped_near_dup}")
    print(f"skipped_paraphrase_cluster: {summary.skipped_paraphrase_cluster}")
    print(f"skipped_bad_claim: {summary.skipped_bad_claim}")
    print(f"skipped_internal_dup: {summary.skipped_internal_dup}")
    print(f"skipped_already_imported: {summary.skipped_already_imported}")
    print(f"destinations: {summary.destinations}")
    print(f"by_family: {summary.by_family}")
    print(f"document_ids: {summary.document_ids}")
    print(f"queue: {args.queue_out}")
    if summary.errors:
        print(f"errors: {summary.errors}")
    return 1 if summary.errors and summary.gems_imported + summary.rest_imported == 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
