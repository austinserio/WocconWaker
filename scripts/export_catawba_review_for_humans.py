#!/usr/bin/env python3
"""Export catawba_link_review_queue.json as a human-readable review package."""
from __future__ import annotations

import json
import re
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_IN = ROOT / "data/catawba_link_review_queue.json"
DEFAULT_MD = ROOT / "data/catawba_link_review_for_humans.md"
DEFAULT_JSON = ROOT / "data/catawba_link_review_for_humans.json"
DEFAULT_DECISIONS = ROOT / "data/catawba_link_decisions.json"

# Mirrors link_catawba_lexicon.py thresholds for explanations.
MIN_FORM_SIM_AUTO = 0.45

DECISION_RESOLVED = frozenset({"approved", "rejected", "alias"})
NUMERALS_11_19 = frozenset(
    f"{n}" for n in (
        "eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
    )
)


def _fold_form(s: Optional[str]) -> str:
    if not s:
        return ""
    text = unicodedata.normalize("NFD", s)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z]", "", text.lower())


def load_decisions(path: Path = DEFAULT_DECISIONS) -> Dict[str, Dict[str, Any]]:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    by_key: Dict[str, Dict[str, Any]] = {}
    for item in data.get("items") or []:
        key = item.get("seed_id") or (item.get("gloss") or "").strip().lower()
        if key:
            by_key[key] = item
    return by_key


def _item_decision_key(item: Dict[str, Any]) -> str:
    return item.get("seed_id") or (item.get("english_gloss") or item.get("english") or item.get("gloss") or "").rstrip("=").strip().lower()


def _lookup_decision(item: Dict[str, Any], decisions: Dict[str, Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    for key in (
        item.get("seed_id"),
        (item.get("english_gloss") or item.get("english") or item.get("gloss") or "").rstrip("=").strip().lower(),
    ):
        if key and key in decisions:
            return decisions[key]
    return None


def _is_likely_alias_candidate(item: Dict[str, Any]) -> bool:
    """Heuristic flags for scholar_conflict rows that may be alias-not-conflict."""
    kind = item.get("match_kind") or ""
    if "scholar_conflict" not in kind:
        return False
    gloss = (item.get("english_gloss") or item.get("english") or item.get("gloss") or "").rstrip("=").strip().lower()
    existing = item.get("rudes_catawba") or item.get("existing_catawba") or ""
    candidate = item.get("staging_catawba") or item.get("catawba_candidate") or ""
    src = item.get("catawba_source") or item.get("source") or ""
    sim = item.get("form_similarity") or 0

    if gloss in NUMERALS_11_19:
        return True

    fe, fc = _fold_form(existing), _fold_form(candidate)
    if "Dutta" in src and fe and fc and len(fc) > len(fe) * 1.15:
        if fe in fc or fc.startswith(fe[: max(3, len(fe) // 2)]) or sim >= 0.4:
            return True

    if sim >= 0.55 and ((" " in existing or "-" in existing) or (fe and fc and len(fc) > len(fe) * 1.2)):
        return True

    if fe and fc and len(fe) >= 4 and fc.startswith(fe[: max(3, len(fe) // 2)]):
        return True

    return False


def _alias_why(item: Dict[str, Any]) -> str:
    gloss = (item.get("english_gloss") or item.get("english") or "").rstrip("=")
    src = _short_source(item.get("catawba_source") or item.get("source"))
    if gloss.lower() in NUMERALS_11_19:
        return (
            f"Teen numerals often show Rudes compound heads vs later attested fused forms "
            f"(e.g. Eleven: dapiné há·ksa? vs pičinedapęhaksa)."
        )
    if "Dutta" in (item.get("catawba_source") or item.get("source") or ""):
        existing = item.get("rudes_catawba") or item.get("existing_catawba") or ""
        candidate = item.get("staging_catawba") or item.get("catawba_candidate") or ""
        fe, fc = _fold_form(existing), _fold_form(candidate)
        if fe and fc and len(fc) > len(fe) * 1.15:
            return (
                f"Dutta/Kaufman attests a longer form ({candidate!r}) while Rudes recorded "
                f"a shorter scholar form ({existing!r}) — consider **alias** if the staging "
                f"form embeds the Rudes head."
            )
    return (
        f"High form similarity ({item.get('form_similarity', 0):.0%}) with different surface "
        f"shapes — may be spelling/segmentation variants of one cognate."
    )


def _short_source(path: str | None) -> str:
    if not path:
        return "(unknown)"
    name = path.replace("Catawba Language_", "").replace(".pdf", "")
    return name.split("_")[0] if "_" in name else name


def _why_no_autofill(item: Dict[str, Any]) -> str:
    conf = item.get("confidence")
    sim = item.get("form_similarity") or 0
    kind = item.get("match_kind") or ""
    app = item.get("rudes_appendix")
    src = item.get("catawba_source") or ""
    tier = item.get("evidence_tier") or ""

    reasons: List[str] = []
    if conf == "gloss_only":
        reasons.append(
            f"English gloss matched but Woccon and Catawba forms look unrelated "
            f"(form similarity {sim:.0%} — below the {MIN_FORM_SIM_AUTO:.0%} safety bar)."
        )
    elif conf == "tentative":
        reasons.append(
            f"Forms are somewhat similar ({sim:.0%}) but not enough to auto-fill without review."
        )
    elif conf == "probable":
        reasons.append(
            f"Forms look fairly similar ({sim:.0%}) but other guardrails blocked auto-fill."
        )

    if kind == "exact_gloss+scholar_conflict":
        reasons.append("Staging lexicon disagrees with Rudes on the Catawba form.")
    if app == 4 and tier == "ps_only":
        reasons.append(
            "Rudes Appendix 4 row: Proto-Siouan only — Rudes left Catawba blank on purpose; "
            "gloss-only matches here are often English coincidences (e.g. bear vs a different word)."
        )
    if app == 2:
        reasons.append("Rudes Appendix 2: scholar often omitted Catawba for linguistic reasons.")
    if "Gatschet" in src:
        reasons.append(
            "Source is Gatschet (vision OCR applied); auto-fill blocked by orthography/trust policy, not missing OCR — prefer Speck/Lieber for seed fills."
        )
    if app == 4 and sim < 0.4:
        reasons.append(f"Appendix 4 requires ≥40% form similarity for auto-fill (this is {sim:.0%}).")
    if conf in ("certain", "probable") and sim >= MIN_FORM_SIM_AUTO and app not in (2, 4) and "Gatschet" not in src:
        reasons.append("Would normally auto-fill — check if seed already has catawba_form or --write-seed not run.")

    return " ".join(reasons) if reasons else "No automatic fill — needs human judgment."


def _crosscheck_why(item: Dict[str, Any]) -> str:
    kind = item.get("match_kind") or ""
    conf = item.get("confidence") or ""
    sim = item.get("form_similarity") or 0

    if conf == "certain" and "scholar_agree" in kind:
        return (
            "Rudes already recorded a Catawba form, and an independent Catawba dictionary "
            f"lists the same word for this English gloss. Spelling variants normalize to the same form "
            f"(similarity {sim:.0%}). This is a sanity check, not a new discovery."
        )
    if "scholar_conflict" in kind:
        return (
            f"English gloss matches, but Rudes's Catawba ({item.get('existing_catawba')!r}) "
            f"and the staging lexicon ({item.get('catawba_candidate')!r}) differ "
            f"(similarity {sim:.0%}). Use **alias** if both are valid forms of the same cognate "
            f"(e.g. scholar head vs attested full compound); **approved** to pick one primary form; "
            f"**rejected** if the gloss match is wrong."
        )
    if kind == "token_overlap":
        return (
            "English glosses share words but are not identical (e.g. compound vs simple). "
            "The link is fuzzy — verify the Catawba word actually means the same thing."
        )
    if conf == "tentative":
        return (
            f"Linked by gloss with moderate form similarity ({sim:.0%}). "
            "Not confident enough for automatic acceptance."
        )
    return "Flagged for manual review."


def _review_question_certain(item: Dict[str, Any]) -> str:
    eng = item.get("english", "").rstrip("=")
    return (
        f"For '{eng}': does the new Catawba source ({_short_source(item.get('catawba_source'))}) "
        f"independently confirm Rudes's Catawba form "
        f"'{item.get('existing_catawba')}' ≈ '{item.get('catawba_candidate')}'? (Yes/No)"
    )


def _review_question_seed_gap(item: Dict[str, Any]) -> str:
    gloss = item.get("gloss") or ""
    return (
        f"For '{gloss}': should we fill the empty Rudes Catawba slot with "
        f"'{item.get('catawba_candidate')}' from {_short_source(item.get('catawba_source'))}? "
        f"Woccon is '{item.get('woccon_reconstituted')}' / Lawson '{item.get('lawson_form')}'. "
        f"Do the Woccon and Catawba forms look like sister words, not just the same English idea? (Yes/No)"
    )


def _review_question_conflict(item: Dict[str, Any]) -> str:
    eng = item.get("english", "").rstrip("=")
    return (
        f"For '{eng}': which Catawba form belongs in the cognate set — "
        f"Rudes '{item.get('existing_catawba')}' or staging '{item.get('catawba_candidate')}' "
        f"(or **alias** = keep both as valid datapoints)?"
    )


def _decision_instructions(decision_types: Dict[str, str]) -> str:
    lines = [
        "Record decisions in `data/catawba_link_decisions.json` (one object per item). "
        "Use these values for `decision`:",
        "",
    ]
    for key in ("approved", "rejected", "alias", "unsure"):
        desc = decision_types.get(key, "")
        lines.append(f"- **{key}** — {desc}")
    lines.extend(
        [
            "",
            "For **alias**, include an `aliases` array with both forms and `role`: "
            "`scholar_head` (Rudes partial/compound head) or `attested_full` (independent attestation). "
            "Example: Eleven — Rudes `dapiné há·ksa?` + Dutta `pičinedapęhaksa`.",
        ]
    )
    return "\n".join(lines)


def _dedupe_crosscheck(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen: set[str] = set()
    out: List[Dict[str, Any]] = []
    for item in items:
        key = item.get("seed_id") or f"{item.get('english')}|{item.get('catawba_candidate')}"
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def build_export(queue: Dict[str, Any], decisions_path: Path = DEFAULT_DECISIONS) -> Dict[str, Any]:
    decisions_file = json.loads(decisions_path.read_text(encoding="utf-8")) if decisions_path.is_file() else {}
    decisions = load_decisions(decisions_path)
    decision_types = decisions_file.get("decision_types") or {}

    cross = queue.get("scholar_crosscheck_queue") or []
    certain_all = [r for r in cross if r.get("confidence") == "certain"]
    certain = _dedupe_crosscheck(certain_all)

    certain_items = []
    for i, item in enumerate(certain, 1):
        dec = _lookup_decision(item, decisions)
        certain_items.append(
            {
                "id": f"certain_{i:02d}",
                "english_gloss": item.get("english", "").rstrip("="),
                "woccon_form": item.get("woccon"),
                "rudes_catawba_seed": item.get("existing_catawba"),
                "new_catawba_from_staging": item.get("catawba_candidate"),
                "form_similarity": item.get("form_similarity"),
                "catawba_source": item.get("catawba_source"),
                "catawba_source_short": _short_source(item.get("catawba_source")),
                "seed_id": item.get("seed_id"),
                "match_kind": item.get("match_kind"),
                "confidence": item.get("confidence"),
                "why_flagged": _crosscheck_why(item),
                "review_question": _review_question_certain(item),
                "recommended_action": "Answer Yes if independent source confirms Rudes; No if source is wrong gloss or bad OCR.",
                "decision": (dec or {}).get("decision"),
                "resolved": (dec or {}).get("decision") in DECISION_RESOLVED,
            }
        )

    conflict_items = []
    tentative_agree_items = []
    for item in cross:
        if item.get("confidence") == "certain":
            continue
        kind = item.get("match_kind") or ""
        bucket = "scholar_conflict" if "scholar_conflict" in kind else "tentative_other"
        if bucket == "scholar_conflict":
            conflict_items.append(item)
        else:
            tentative_agree_items.append(item)

    # Dedupe conflict by seed_id
    conflict_deduped = _dedupe_crosscheck(conflict_items)
    conflict_resolved = 0
    alias_likely: List[Dict[str, Any]] = []
    conflict_export: List[Dict[str, Any]] = []

    for r in conflict_deduped:
        dec = _lookup_decision(r, decisions)
        likely_alias = _is_likely_alias_candidate(r)
        resolved = (dec or {}).get("decision") in DECISION_RESOLVED
        if resolved:
            conflict_resolved += 1
        entry = {
            "english_gloss": r.get("english", "").rstrip("="),
            "woccon_form": r.get("woccon"),
            "rudes_catawba": r.get("existing_catawba"),
            "staging_catawba": r.get("catawba_candidate"),
            "form_similarity": r.get("form_similarity"),
            "source": _short_source(r.get("catawba_source")),
            "seed_id": r.get("seed_id"),
            "why_flagged": _crosscheck_why(r),
            "review_question": _review_question_conflict(r),
            "recommended_action": (
                "Use **alias** when both forms are valid (scholar head vs attested full); "
                "**approved** to pick one primary; **rejected** for false gloss match."
            ),
            "likely_alias_candidate": likely_alias,
            "alias_hint": _alias_why(r) if likely_alias else None,
            "decision": (dec or {}).get("decision"),
            "resolved": resolved,
        }
        conflict_export.append(entry)
        if likely_alias and not resolved:
            alias_likely.append(entry)

    scholar_groups = {
        "certain_crosschecks": {
            "count": len(certain_items),
            "plain_english": (
                "These are the easy ones: Rudes and a Catawba dictionary agree on the same word "
                "for the same English meaning. You are checking that our automated link is correct, "
                "not deciding linguistics from scratch."
            ),
            "items": certain_items,
        },
        "scholar_conflict": {
            "count": len(conflict_deduped),
            "unresolved_count": len(conflict_deduped) - conflict_resolved,
            "plain_english": (
                "Rudes recorded one Catawba word and our extracted lexicon has a different word "
                "for the same English gloss. Often this is OCR error or a wrong gloss — but "
                "teen numerals and Dutta full compounds may be **alias** cases (keep both forms)."
            ),
            "items": conflict_export,
        },
        "tentative_other": {
            "count": len(tentative_agree_items),
            "plain_english": (
                "Fuzzy English gloss overlap (not exact match) or weak form similarity. "
                "Treat as 'maybe related' until a linguist confirms."
            ),
            "items": [
                {
                    "english_gloss": r.get("english", "").rstrip("="),
                    "woccon_form": r.get("woccon"),
                    "rudes_catawba": r.get("existing_catawba"),
                    "staging_catawba": r.get("catawba_candidate"),
                    "form_similarity": r.get("form_similarity"),
                    "match_kind": r.get("match_kind"),
                    "why_flagged": _crosscheck_why(r),
                    "review_question": f"Is '{r.get('english')}' the same concept in both languages here?",
                    "recommended_action": "Linguist review — likely not a non-linguist yes/no task.",
                }
                for r in tentative_agree_items
            ],
        },
    }

    seed_gaps = []
    gloss_only = []
    for item in queue.get("seed_gap_queue") or []:
        entry = {
            "seed_id": item.get("seed_id"),
            "english_gloss": item.get("gloss"),
            "woccon_reconstituted": item.get("woccon_reconstituted"),
            "lawson_form": item.get("lawson_form"),
            "rudes_appendix": item.get("rudes_appendix"),
            "evidence_tier": item.get("evidence_tier"),
            "proposed_catawba": item.get("catawba_candidate"),
            "catawba_source": item.get("catawba_source"),
            "catawba_source_short": _short_source(item.get("catawba_source")),
            "form_similarity": item.get("form_similarity"),
            "confidence": item.get("confidence"),
            "match_kind": item.get("match_kind"),
            "why_flagged": _why_no_autofill(item),
            "review_question": _review_question_seed_gap(item),
            "recommended_action": (
                "Yes only if Woccon and Catawba forms look related by sound, not just English meaning. "
                "No if gloss-only collision (especially Appendix 4)."
            ),
        }
        seed_gaps.append(entry)
        if item.get("confidence") == "gloss_only":
            gloss_only.append(entry)

    return {
        "version": 2,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "source_queue": str(DEFAULT_IN.relative_to(ROOT)),
        "decisions_file": str(DEFAULT_DECISIONS.relative_to(ROOT)),
        "instructions": queue.get("instructions"),
        "decision_instructions": _decision_instructions(decision_types),
        "summary": {
            "certain_crosschecks_unique": len(certain_items),
            "certain_crosschecks_raw": len(certain_all),
            "scholar_conflict": len(conflict_deduped),
            "scholar_conflict_unresolved": len(conflict_deduped) - conflict_resolved,
            "scholar_conflict_resolved": conflict_resolved,
            "likely_alias_candidates": len(alias_likely),
            "seed_gap_total": len(seed_gaps),
            "seed_gap_gloss_only": len(gloss_only),
        },
        "certain_crosschecks": certain_items,
        "scholar_crosscheck_by_reason": scholar_groups,
        "likely_alias_candidates": alias_likely,
        "seed_gap_queue": seed_gaps,
        "gloss_only_warning": {
            "count": len(gloss_only),
            "plain_english": (
                "These matched only because English words coincide (e.g. 'bear' the animal). "
                "The Woccon and Catawba forms do not look like cognates. Default answer: No."
            ),
            "items": gloss_only,
        },
    }


def render_markdown(data: Dict[str, Any]) -> str:
    s = data["summary"]
    lines: List[str] = [
        "# Catawba Link Review — Human Session Guide",
        "",
        f"*Generated {data['generated_at']} from `{data['source_queue']}`*",
        "",
        "## How to use this document",
        "",
        data.get("instructions", ""),
        "",
        data.get("decision_instructions", ""),
        "",
        "Each item has a **review question**, **why it was flagged**, and a **recommended action**.",
        "",
        f"**Summary:** {s['scholar_conflict']} scholar conflicts "
        f"({s.get('scholar_conflict_unresolved', s['scholar_conflict'])} unresolved, "
        f"{s.get('scholar_conflict_resolved', 0)} decided in `{data.get('decisions_file', 'catawba_link_decisions.json')}`); "
        f"{s.get('likely_alias_candidates', 0)} flagged as likely **alias** candidates.",
        "",
        "---",
        "",
        f"## Part 1 — Certain crosschecks ({s['certain_crosschecks_unique']} unique)",
        "",
        "These confirm Rudes against an independent Catawba dictionary. "
        "**Best task for a non-linguist** if you compare spellings side by side.",
        "",
    ]

    for item in data["certain_crosschecks"]:
        lines.extend(
            [
                f"### {item['id']}: {item['english_gloss']}",
                "",
                f"| Field | Value |",
                f"|-------|-------|",
                f"| Woccon | {item['woccon_form']} |",
                f"| Rudes Catawba (seed) | {item['rudes_catawba_seed']} |",
                f"| New Catawba (staging) | {item['new_catawba_from_staging']} |",
                f"| Form similarity | {item['form_similarity']} |",
                f"| Source | {item['catawba_source_short']} |",
                f"| Seed ID | {item['seed_id']} |",
                "",
                f"**Why flagged:** {item['why_flagged']}",
                "",
                f"**Review question:** {item['review_question']}",
                "",
                f"**Recommended action:** {item['recommended_action']}",
                "",
                f"**Decision options:** ☐ approved  ☐ rejected  ☐ alias  ☐ unsure"
                + (f"  — *recorded: **{item['decision']}***" if item.get("decision") else ""),
                "",
            ]
        )

    alias_likely = data.get("likely_alias_candidates") or []
    if alias_likely:
        lines.extend(
            [
                "---",
                "",
                f"## Likely alias candidates ({len(alias_likely)} unresolved)",
                "",
                "These scholar-conflict rows look like **same cognate, two valid forms** "
                "(teen numerals, Dutta full compounds vs Rudes heads, high-sim compounds). "
                "Prefer **alias** over forcing a single winner.",
                "",
            ]
        )
        for item in alias_likely:
            tag = " ✓ decided" if item.get("resolved") else ""
            lines.append(
                f"- **{item['english_gloss']}**{tag} — Rudes `{item['rudes_catawba']}` vs "
                f"staging `{item['staging_catawba']}` (sim {item.get('form_similarity')}). "
                f"{item.get('alias_hint', '')}"
            )
        lines.append("")

    lines.extend(["---", "", "## Part 2 — Scholar crosscheck (uncertain items)", ""])

    for group_key in ("scholar_conflict", "tentative_other"):
        group = data["scholar_crosscheck_by_reason"][group_key]
        title = "Scholar conflict" if group_key == "scholar_conflict" else "Tentative / fuzzy match"
        lines.extend(
            [
                f"### {title} ({group['count']} items)",
                "",
                group["plain_english"],
                "",
            ]
        )
        for item in group["items"][:15]:
            if item.get("resolved"):
                continue
            alias_tag = " 🔀 alias?" if item.get("likely_alias_candidate") else ""
            lines.append(
                f"- **{item['english_gloss']}**{alias_tag} — Woccon `{item['woccon_form']}` | "
                f"Rudes `{item['rudes_catawba']}` vs staging `{item['staging_catawba']}` "
                f"(sim {item.get('form_similarity')}). {item['why_flagged'][:120]}…"
            )
        unresolved = [i for i in group["items"] if not i.get("resolved")]
        shown = min(15, len(unresolved))
        if len(unresolved) > shown:
            lines.append(f"- *…and {len(unresolved) - shown} more unresolved in JSON export*")
        elif group["count"] > len(unresolved):
            lines.append(
                f"- *{group['count'] - len(unresolved)} item(s) resolved via "
                f"`{data.get('decisions_file', 'catawba_link_decisions.json')}`*"
            )
        lines.append("")

    lines.extend(
        [
            "---",
            "",
            f"## Part 3 — Seed gap queue ({data['summary']['seed_gap_total']} items)",
            "",
            "Rudes left Catawba blank. System found a candidate but did **not** auto-fill.",
            "",
        ]
    )

    for item in data["seed_gap_queue"]:
        lines.extend(
            [
                f"### {item['seed_id']}: {item['english_gloss']}",
                "",
                f"- Woccon (Rudes): `{item['woccon_reconstituted']}` | Lawson: `{item['lawson_form']}`",
                f"- Proposed Catawba: `{item['proposed_catawba']}` ({item['catawba_source_short']})",
                f"- Confidence: **{item['confidence']}** | Form similarity: {item['form_similarity']}",
                f"- Appendix {item['rudes_appendix']} ({item['evidence_tier']})",
                f"- **Why no auto-fill:** {item['why_flagged']}",
                f"- **Question:** {item['review_question']}",
                "",
                "**Decision options:** ☐ approved  ☐ rejected  ☐ alias  ☐ unsure",
                "",
            ]
        )

    gloss = data["gloss_only_warning"]
    lines.extend(
        [
            "---",
            "",
            f"## Gloss-only collisions ({gloss['count']} items) — default **No**",
            "",
            gloss["plain_english"],
            "",
        ]
    )
    for item in gloss["items"]:
        lines.append(
            f"- **{item['english_gloss']}**: Woccon `{item['woccon_reconstituted']}` vs "
            f"Catawba `{item['proposed_catawba']}` (sim {item['form_similarity']})"
        )

    return "\n".join(lines) + "\n"


def main() -> int:
    in_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_IN
    queue = json.loads(in_path.read_text(encoding="utf-8"))
    data = build_export(queue)

    DEFAULT_JSON.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    DEFAULT_MD.write_text(render_markdown(data), encoding="utf-8")

    s = data["summary"]
    print(f"Wrote {DEFAULT_MD}")
    print(f"Wrote {DEFAULT_JSON}")
    print(
        f"certain={s['certain_crosschecks_unique']} (raw {s['certain_crosschecks_raw']}) "
        f"conflict={s['scholar_conflict']} unresolved={s.get('scholar_conflict_unresolved', s['scholar_conflict'])} "
        f"alias_candidates={s.get('likely_alias_candidates', 0)} "
        f"seed_gaps={s['seed_gap_total']} gloss_only={s['seed_gap_gloss_only']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
