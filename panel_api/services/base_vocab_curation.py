"""Durable base-vocabulary curation applied after Doc sync / dedupe.

Keeps scholarly + community policy across ``import_base_vocab`` so
Documentation of Woccon Words sync cannot resurrect duplicate heads.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from panel_api.db import CanonicalLexicon
from panel_api.services.base_vocab import _merge_base_into_winner
from panel_api.services.lexicon_classifier import apply_lexicon_classification
from panel_api.services.pronunciation import normalize_pronunciation
from panel_api.services.vocab_match import normalize_woccon

log = logging.getLogger("base_vocab_curation")

CURATION_METHOD = "manual_curation"

# Woccon forms that sync must not re-promote to base; curation owns them.
PROTECTED_VARIANT_FORMS = frozenset(
    normalize_woccon(w)
    for w in (
        "Yuncor",
        "pea",
        "Sonne",
    )
)

# Doc gloss overrides: Lawson/Doc label → curated english on that woccon head.
ENGLISH_OVERRIDES = {
    normalize_woccon("Yuh-hor"): "wind blowing",
}

WIND_RUDES_NOTE = (
    "Rudes (2000), p. 240: yuh 'wind'. "
    "English-Woccon community note: Waccamaw Siouan speakers prefer Yuncor "
    "(kept as linked alternate)."
)
YUNCOR_NOTE = (
    "Community alternate (English-Woccon): "
    "Wind= yuh [Rudes(2000), 240] (* Waccamaw Siouan say it is Yuncor)."
)
TEN_RUDES_NOTE = (
    "Rudes/Carter ten-root [pi ~ wi], attested as pea in compounds "
    "(e.g. Tonne hauk pea 'eleven', Winnop 'twenty'). "
    "Scholarly alternate; the teaching form is English-Woccon's soone noponne."
)
SOONE_NOTE = (
    "Teaching form (English-Woccon: Ten= soone noponne). "
    "Rudes: Lawson's (Soone noponne) 'Ten' is an error for 'Eleven' "
    "(noponne = 'one' / *napiné). Carter: Soone ≈ 'more than' (cf. Lakhota sapa); "
    "true ten-root is [pi ~ wi]."
)
SONNE_NOTE = (
    "Fragment of Lawson (Sonne noponne); not a standalone ten-root. "
    "See notes on soone noponne / pea."
)


def is_protected_curated_variant(woccon: str) -> bool:
    return normalize_woccon(woccon) in PROTECTED_VARIANT_FORMS


def curated_english_override(woccon: str) -> Optional[str]:
    return ENGLISH_OVERRIDES.get(normalize_woccon(woccon))


def _rows_for_form(
    db: Session, woccon: str, *, english: Optional[str] = None
) -> List[CanonicalLexicon]:
    key = normalize_woccon(woccon)
    rows = (
        db.query(CanonicalLexicon)
        .filter(CanonicalLexicon.woccon_normalized == key)
        .all()
    )
    if english is None:
        return rows
    eng = english.strip().lower()
    return [r for r in rows if (r.english or "").strip().lower() == eng]


def _ensure_base(
    db: Session,
    *,
    woccon: str,
    english: str,
    pos: str,
    pronunciation: Optional[str],
    excerpt: str,
    source: str = "curated",
) -> CanonicalLexicon:
    key = normalize_woccon(woccon)
    row = (
        db.query(CanonicalLexicon)
        .filter(
            CanonicalLexicon.is_base_entry.is_(True),
            CanonicalLexicon.woccon_normalized == key,
        )
        .first()
    )
    if row:
        if (row.english or "").strip().lower() != english.lower():
            # Prefer exact gloss match among bases with this woccon.
            for candidate in _rows_for_form(db, woccon):
                if candidate.is_base_entry and (candidate.english or "").strip().lower() == english.lower():
                    row = candidate
                    break
        row.english = english
        row.pronunciation = normalize_pronunciation(pronunciation or row.pronunciation)
        row.source_excerpt = excerpt
        row.provenance_status = "manual"
        row.is_base_entry = True
        row.base_entry_id = None
        apply_lexicon_classification(row, row.woccon, row.english, row.pos or pos, row.source)
        return row

    # Promote an existing non-base row with this form if present.
    existing = (
        db.query(CanonicalLexicon)
        .filter(CanonicalLexicon.woccon_normalized == key)
        .first()
    )
    if existing:
        existing.woccon = woccon
        existing.english = english
        existing.woccon_normalized = key
        existing.pos = existing.pos or pos
        existing.pronunciation = normalize_pronunciation(
            pronunciation or existing.pronunciation
        )
        existing.source_excerpt = excerpt
        existing.provenance_status = "manual"
        existing.is_base_entry = True
        existing.base_entry_id = None
        existing.base_match_method = None
        existing.base_match_score = None
        if not existing.source:
            existing.source = source
        apply_lexicon_classification(
            existing, existing.woccon, existing.english, existing.pos, existing.source
        )
        return existing

    row = CanonicalLexicon(
        woccon=woccon,
        english=english,
        pos=pos,
        pronunciation=normalize_pronunciation(pronunciation),
        source=source,
        woccon_normalized=key,
        is_base_entry=True,
        source_excerpt=excerpt,
        provenance_status="manual",
    )
    apply_lexicon_classification(row, woccon, english, pos, source)
    db.add(row)
    db.flush()
    return row


def _demote_keep_pronunciation(
    db: Session,
    winner: CanonicalLexicon,
    loser: CanonicalLexicon,
    *,
    excerpt: str,
) -> None:
    if loser.id == winner.id:
        return
    saved_pron = loser.pronunciation
    winner_pron = winner.pronunciation
    _merge_base_into_winner(
        db, winner, loser, score=1.0, method=CURATION_METHOD
    )
    winner.pronunciation = winner_pron
    loser.pronunciation = saved_pron
    loser.base_match_method = CURATION_METHOD
    loser.source_excerpt = excerpt
    loser.provenance_status = "manual"


def _demote_forms_under(
    db: Session,
    winner: CanonicalLexicon,
    *,
    forms: List[tuple[str, str]],
    english: str,
) -> List[str]:
    """Demote each (woccon, excerpt) for gloss ``english`` under winner."""
    demoted: List[str] = []
    for woccon, excerpt in forms:
        for row in list(_rows_for_form(db, woccon)):
            if row.id == winner.id:
                continue
            # Only touch rows that share the teaching gloss (or were already linked).
            eng = (row.english or "").strip().lower()
            if eng != english.lower() and row.base_entry_id != winner.id:
                continue
            if row.is_base_entry:
                _demote_keep_pronunciation(db, winner, row, excerpt=excerpt)
                demoted.append(row.woccon)
            else:
                row.base_entry_id = winner.id
                row.base_match_score = 1.0
                row.base_match_method = CURATION_METHOD
                row.source_excerpt = excerpt
                row.provenance_status = "manual"
                row.english = english
                demoted.append(row.woccon)
    return demoted


def _dedupe_variants_under(db: Session, base: CanonicalLexicon) -> int:
    variants = (
        db.query(CanonicalLexicon)
        .filter(
            CanonicalLexicon.base_entry_id == base.id,
            CanonicalLexicon.is_base_entry.is_(False),
        )
        .all()
    )
    by_key: Dict[str, List[CanonicalLexicon]] = {}
    for v in variants:
        by_key.setdefault(normalize_woccon(v.woccon), []).append(v)

    deleted = 0
    for rows in by_key.values():
        if len(rows) < 2:
            continue

        def score(r: CanonicalLexicon) -> tuple:
            return (
                1 if r.base_match_method == CURATION_METHOD else 0,
                1 if (r.source_excerpt or "").strip() else 0,
                1 if (r.pronunciation or "").strip() else 0,
                len(r.source_excerpt or ""),
            )

        rows_sorted = sorted(rows, key=score, reverse=True)
        for loser in rows_sorted[1:]:
            db.delete(loser)
            deleted += 1
    return deleted


def curate_wind(db: Session) -> Dict[str, Any]:
    # Seed pronunciation from a Yuncor row if yuh is new.
    yuncor_rows = _rows_for_form(db, "Yuncor")
    seed_pron = next(
        (r.pronunciation for r in yuncor_rows if (r.pronunciation or "").strip()),
        "yuh",
    )
    yuh = _ensure_base(
        db,
        woccon="yuh",
        english="wind",
        pos="noun",
        pronunciation=seed_pron if normalize_pronunciation(seed_pron) else "yuh",
        excerpt=WIND_RUDES_NOTE,
    )
    if not yuh.pronunciation:
        yuh.pronunciation = normalize_pronunciation("yuh")

    demoted = _demote_forms_under(
        db,
        yuh,
        forms=[("Yuncor", YUNCOR_NOTE)],
        english="wind",
    )
    # Community alt should not keep the Rudes guide string.
    for row in _rows_for_form(db, "Yuncor"):
        if row.base_entry_id == yuh.id:
            row.pronunciation = None
            row.english = "wind"
            row.source_excerpt = YUNCOR_NOTE

    # Yuh-hor is a separate head (wind blowing), not a wind variant.
    for row in _rows_for_form(db, "Yuh-hor"):
        row.english = "wind blowing"
        row.source_excerpt = (
            "English-Woccon: Wind blowing= yuh-hor (yoo-hor). "
            "Kept separate from yuh 'wind' (Rudes 2000)."
        )
        row.provenance_status = "manual"
        if not row.is_base_entry:
            # Detach from wind cluster if previously linked.
            row.is_base_entry = True
            row.base_entry_id = None
            row.base_match_method = None
            row.base_match_score = None
        apply_lexicon_classification(
            row, row.woccon, row.english, row.pos or "noun", row.source
        )

    deleted = _dedupe_variants_under(db, yuh)
    return {
        "primary": yuh.woccon,
        "primary_id": yuh.id,
        "demoted": demoted,
        "variants_deduped": deleted,
    }


def curate_ten(db: Session) -> Dict[str, Any]:
    """English-Woccon (Ten= soone noponne) is the teaching head; pea stays linked.

    Decided 2026-12-19: English-Woccon is the authoritative source, so the community form
    wins over the Rudes/Carter ten-root. pea keeps its scholarly note as a linked variant.
    """
    soone_rows = _rows_for_form(db, "soone noponne", english="ten") or _rows_for_form(
        db, "soone noponne"
    )
    if not soone_rows:
        log.warning("curate_ten: no soone noponne row found; skip")
        return {"skipped": True, "reason": "missing_soone_noponne"}

    head = next((r for r in soone_rows if r.is_base_entry), soone_rows[0])
    head = _ensure_base(
        db,
        woccon=head.woccon or "soone noponne",
        english="ten",
        pos=head.pos or "numeral",
        pronunciation=head.pronunciation,  # English-Woccon guide (SUE-nay no-po-nay)
        excerpt=SOONE_NOTE,
        source=head.source or "vocab_base",
    )
    demoted = _demote_forms_under(
        db,
        head,
        forms=[
            ("pea", TEN_RUDES_NOTE),
            ("Sonne", SONNE_NOTE),
        ],
        english="ten",
    )
    deleted = _dedupe_variants_under(db, head)
    return {
        "primary": head.woccon,
        "primary_id": head.id,
        "demoted": demoted,
        "variants_deduped": deleted,
    }


# Copying errors in secondary lists, corrected against Lawson's printed page. Each entry:
# (wrong form, English gloss, correct form, note). Rows with the wrong form and that gloss are
# corrected after every sync, so re-importing the list that carries the error cannot bring it back.
FORM_CORRECTIONS = [
    (
        "after",
        "swan",
        "atter",
        "Corrected from 'after': Lawson (1709) prints 'A Swan ... Atter' in his Woccon table, "
        "and English-Woccon has Swan=atter. 'after' in Documentation of Woccon Words and the "
        "Rudes article extraction is a copying error (t read as f).",
    ),
]


def curate_form_corrections(db: Session) -> Dict[str, Any]:
    """Fix known copying errors, then drop variants that only repeat their head's form."""
    fixed = 0
    removed = 0
    for wrong, gloss, right, note in FORM_CORRECTIONS:
        for row in _rows_for_form(db, wrong):
            if (row.english or "").strip().lower() != gloss:
                continue
            row.woccon = right.capitalize() if (row.woccon or "")[:1].isupper() else right
            row.woccon_normalized = normalize_woccon(row.woccon)
            row.base_match_method = CURATION_METHOD
            if not (row.source_excerpt or "").strip():
                row.source_excerpt = note
            fixed += 1
        db.flush()
        heads = [r for r in _rows_for_form(db, right) if r.is_base_entry
                 and (r.english or "").strip().lower() == gloss]
        for head in heads:
            for v in db.query(CanonicalLexicon).filter(
                CanonicalLexicon.base_entry_id == head.id,
                CanonicalLexicon.is_base_entry.is_(False),
            ).all():
                if normalize_woccon(v.woccon) == head.woccon_normalized:
                    db.delete(v)
                    removed += 1
    return {"fixed": fixed, "duplicate_variants_removed": removed}


def apply_base_vocab_curation(db: Session) -> Dict[str, Any]:
    """Apply durable headword policy. Safe to run repeatedly after sync."""
    wind = curate_wind(db)
    ten = curate_ten(db)
    corrections = curate_form_corrections(db)
    db.flush()
    log.info("Base vocab curation: wind=%s ten=%s corrections=%s", wind, ten, corrections)
    return {"wind": wind, "ten": ten, "corrections": corrections}
