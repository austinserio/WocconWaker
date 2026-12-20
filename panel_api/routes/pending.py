from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from panel_api.db import CanonicalLexicon, PendingCatawbaLexicon, PendingLexicon, PendingRule, SourceDocument
from panel_api.deps import DbSession, RequireWorker
from panel_api.schemas import (
    BulkStatusRequest,
    CatawbaGrammarDraftOut,
    CatawbaGrammarDraftPatch,
    CatawbaGrammarStatsOut,
    ComparativeLinkDecisionPatch,
    ComparativeLinkOut,
    ComparativeLinkStatsOut,
    LinkBaseRequest,
    PendingCatawbaListResponse,
    PendingCatawbaOut,
    PendingCatawbaPatch,
    PendingCatawbaStatsOut,
    PendingCatawbaSourceOut,
    PendingLexiconCreate,
    PendingLexiconOut,
    PendingLexiconPatch,
    PendingRuleCreate,
    PendingRuleOut,
    PendingRulePatch,
)
from panel_api.services.audit import write_audit
from panel_api.services.duplicates import find_lexicon_duplicate, find_rule_duplicate
from panel_api.services.vocab_match import apply_base_link_to_pending
from panel_api.lexicon_taxonomy import LESSON_BAND_IDS, TEACHING_UNIT_IDS, WORD_CLASS_IDS
from panel_api.services.lexicon_classifier import apply_lexicon_classification
from panel_api.services.rule_classifier import apply_classification_to_rule
from panel_api.services.serializers import pending_catawba_out, pending_lexicon_out, pending_rule_out
from panel_api.services import comparative_links
from panel_api.services import catawba_grammar as catawba_grammar_svc
from panel_api.services.staging_sync import counts_from_staging_file, load_link_review_stats
from panel_api.taxonomy import CONSTRUCTION_IDS, DOMAIN_IDS, POS_IDS

router = APIRouter(prefix="/pending", tags=["pending"])


def _require_woccon_source(db: Session, source_document_id: Optional[str], *, for_rules: bool) -> None:
    """Source-material gate: block manual pending rows tied to Catawba/context documents."""
    if not source_document_id:
        return
    doc = db.get(SourceDocument, source_document_id)
    if not doc:
        return
    from content_language import allows_woccon_lexicon, allows_woccon_rules

    allowed = allows_woccon_rules(doc.content_language) if for_rules else allows_woccon_lexicon(doc.content_language)
    if not allowed:
        detail = (
            "Catawba/context sources cannot create Woccon pending rules"
            if for_rules
            else "Catawba/context sources cannot create Woccon pending lexicon entries"
        )
        raise HTTPException(status_code=400, detail=detail)


_LEXICON_CONTENT_FIELDS = frozenset(
    {"woccon", "english", "pos", "pronunciation", "source_page", "source_page_end", "source_excerpt"}
)
_RULE_CONTENT_FIELDS = frozenset(
    {"content", "category", "source_page", "source_page_end", "source_excerpt"}
)
_CATAWBA_CONTENT_FIELDS = frozenset(
    {"catawba", "english", "pos", "woccon_cited", "source_page", "source_page_end", "source_excerpt"}
)


def _validate_lexicon_taxonomy(data: dict) -> None:
    for k, ids in (
        ("teaching_unit", TEACHING_UNIT_IDS),
        ("word_class", WORD_CLASS_IDS),
        ("lesson_band", LESSON_BAND_IDS),
    ):
        v = data.get(k)
        if v is not None and v not in ids:
            raise HTTPException(status_code=400, detail=f"Invalid {k}: {v}")


def _validate_rule_taxonomy(data: dict) -> None:
    for k, ids in (
        ("grammar_domain", DOMAIN_IDS),
        ("pos_tag", POS_IDS),
        ("construction_type", CONSTRUCTION_IDS),
    ):
        v = data.get(k)
        if v is not None and v not in ids:
            raise HTTPException(status_code=400, detail=f"Invalid {k}: {v}")


def _maybe_mark_modified(row, data: dict, content_fields: frozenset) -> None:
    if row.status in ("approved", "rejected", "committed"):
        return
    if content_fields.intersection(data.keys()) and "status" not in data:
        row.status = "modified"


@router.get("/lexicon", response_model=List[PendingLexiconOut])
def list_pending_lexicon(
    db: DbSession,
    user: RequireWorker,
    status: Optional[str] = Query(None),
    document_id: Optional[str] = Query(None),
    duplicate_only: bool = Query(False),
    unmatched_only: bool = Query(False),
):
    q = db.query(PendingLexicon)
    if status:
        if status == "pending":
            q = q.filter(PendingLexicon.status.in_(["pending", "modified"]))
        else:
            q = q.filter(PendingLexicon.status == status)
    if document_id:
        q = q.filter(PendingLexicon.source_document_id == document_id)
    if duplicate_only:
        q = q.filter(PendingLexicon.duplicate_of_id.isnot(None))
    if unmatched_only:
        q = q.filter(PendingLexicon.match_status == "unmatched")
    return [pending_lexicon_out(db, r) for r in q.order_by(PendingLexicon.created_at.desc()).all()]


@router.post("/lexicon", response_model=PendingLexiconOut, status_code=201)
def create_pending_lexicon(body: PendingLexiconCreate, db: DbSession, user: RequireWorker):
    data = body.model_dump()
    _validate_lexicon_taxonomy(data)
    if data.get("source_document_id") and not db.get(SourceDocument, data["source_document_id"]):
        raise HTTPException(status_code=400, detail="Invalid source_document_id")
    _require_woccon_source(db, data.get("source_document_id"), for_rules=False)

    row = PendingLexicon(
        woccon=data["woccon"],
        english=data["english"],
        pos=data.get("pos") or "unknown",
        pronunciation=data.get("pronunciation"),
        source_document_id=data.get("source_document_id"),
        source_page=data.get("source_page"),
        source_page_end=data.get("source_page_end"),
        source_excerpt=data.get("source_excerpt"),
        reviewer_notes=data.get("reviewer_notes"),
        status="pending",
        provenance_status="manual",
    )
    if data.get("teaching_unit"):
        row.teaching_unit = data["teaching_unit"]
    if data.get("word_class"):
        row.word_class = data["word_class"]
    if data.get("lesson_band"):
        row.lesson_band = data["lesson_band"]
    if not all(data.get(k) for k in ("teaching_unit", "word_class", "lesson_band")):
        apply_lexicon_classification(row, row.woccon, row.english, row.pos, None)

    dup_id, dup_score, _ = find_lexicon_duplicate(db, row.woccon, row.english)
    row.duplicate_of_id = dup_id
    row.duplicate_score = dup_score
    apply_base_link_to_pending(row, db)

    db.add(row)
    db.flush()
    write_audit(
        db,
        entity_type="pending_lexicon",
        entity_id=row.id,
        action="create",
        user_id=user.id,
        payload={"woccon": row.woccon, "english": row.english},
    )
    db.commit()
    db.refresh(row)
    return pending_lexicon_out(db, row)


@router.patch("/lexicon/{row_id}", response_model=PendingLexiconOut)
def patch_pending_lexicon(row_id: str, body: PendingLexiconPatch, db: DbSession, user: RequireWorker):
    row = db.get(PendingLexicon, row_id)
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    data = body.model_dump(exclude_unset=True)
    _validate_lexicon_taxonomy(data)
    for k, v in data.items():
        setattr(row, k, v)
    _maybe_mark_modified(row, data, _LEXICON_CONTENT_FIELDS)
    if "woccon" in data or "english" in data:
        dup_id, dup_score, _ = find_lexicon_duplicate(db, row.woccon, row.english)
        row.duplicate_of_id = dup_id
        row.duplicate_score = dup_score
        if row.match_status != "manual":
            apply_base_link_to_pending(row, db)
    if any(k in data for k in ("woccon", "english", "pos")) and not any(
        k in data for k in ("teaching_unit", "word_class", "lesson_band")
    ):
        apply_lexicon_classification(row, row.woccon, row.english, row.pos, None)
    if any(k in data for k in ("source_page", "source_page_end", "source_excerpt")):
        row.provenance_status = "manual"
    db.commit()
    db.refresh(row)
    return pending_lexicon_out(db, row)


@router.post("/lexicon/{row_id}/link-base", response_model=PendingLexiconOut)
def link_pending_to_base(row_id: str, body: LinkBaseRequest, db: DbSession, user: RequireWorker):
    row = db.get(PendingLexicon, row_id)
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    base = db.get(CanonicalLexicon, body.base_entry_id)
    if not base or not base.is_base_entry:
        raise HTTPException(status_code=400, detail="Invalid base entry")
    row.base_entry_id = base.id
    row.base_match_score = 1.0
    row.base_match_method = "manual"
    row.match_status = "manual"
    db.commit()
    db.refresh(row)
    return pending_lexicon_out(db, row)


@router.post("/lexicon/{row_id}/promote-base", response_model=PendingLexiconOut)
def promote_pending_to_base(row_id: str, db: DbSession, user: RequireWorker):
    row = db.get(PendingLexicon, row_id)
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    key = (row.woccon or "").strip().lower()
    existing = (
        db.query(CanonicalLexicon)
        .filter(CanonicalLexicon.is_base_entry.is_(True), CanonicalLexicon.woccon_normalized == key)
        .first()
    )
    if existing:
        row.base_entry_id = existing.id
        row.match_status = "matched"
    else:
        from panel_api.services.base_vocab import ensure_vocab_base_document

        doc = ensure_vocab_base_document(db)
        base_row = CanonicalLexicon(
            woccon=row.woccon,
            english=row.english,
            pos=row.pos,
            pronunciation=row.pronunciation,
            source="vocab_base",
            source_url=row.source_url,
            source_document_id=doc.id if doc else row.source_document_id,
            woccon_normalized=key,
            is_base_entry=True,
            sort_order=(
                db.query(CanonicalLexicon).filter(CanonicalLexicon.is_base_entry.is_(True)).count()
            ),
        )
        apply_lexicon_classification(base_row, row.woccon, row.english, row.pos, "vocab_base")
        db.add(base_row)
        db.flush()
        row.base_entry_id = base_row.id
        row.match_status = "manual"
    row.base_match_method = "manual"
    row.base_match_score = 1.0
    row.status = "approved"
    db.commit()
    db.refresh(row)
    return pending_lexicon_out(db, row)


@router.post("/lexicon/bulk")
def bulk_lexicon(body: BulkStatusRequest, db: DbSession, user: RequireWorker):
    updated = 0
    for row in db.query(PendingLexicon).filter(PendingLexicon.id.in_(body.ids)).all():
        row.status = body.status
        updated += 1
    db.commit()
    return {"updated": updated}


@router.get("/rules", response_model=List[PendingRuleOut])
def list_pending_rules(
    db: DbSession,
    user: RequireWorker,
    status: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    document_id: Optional[str] = Query(None),
    duplicate_only: bool = Query(False),
):
    q = db.query(PendingRule)
    if status:
        if status == "pending":
            q = q.filter(PendingRule.status.in_(["pending", "modified"]))
        else:
            q = q.filter(PendingRule.status == status)
    if category:
        q = q.filter(PendingRule.category == category)
    if document_id:
        q = q.filter(PendingRule.source_document_id == document_id)
    if duplicate_only:
        q = q.filter(PendingRule.duplicate_of_id.isnot(None))
    return [pending_rule_out(db, r) for r in q.order_by(PendingRule.created_at.desc()).all()]


@router.post("/rules", response_model=PendingRuleOut, status_code=201)
def create_pending_rule(body: PendingRuleCreate, db: DbSession, user: RequireWorker):
    data = body.model_dump()
    _validate_rule_taxonomy(data)
    if data.get("source_document_id") and not db.get(SourceDocument, data["source_document_id"]):
        raise HTTPException(status_code=400, detail="Invalid source_document_id")
    _require_woccon_source(db, data.get("source_document_id"), for_rules=True)

    row = PendingRule(
        category=data["category"],
        content=data["content"],
        source_document_id=data.get("source_document_id"),
        grammar_domain=data.get("grammar_domain"),
        pos_tag=data.get("pos_tag"),
        construction_type=data.get("construction_type"),
        source_page=data.get("source_page"),
        source_page_end=data.get("source_page_end"),
        source_excerpt=data.get("source_excerpt"),
        reviewer_notes=data.get("reviewer_notes"),
        status="pending",
        provenance_status="manual",
    )
    if row.category == "grammar" and not any(
        data.get(k) for k in ("grammar_domain", "pos_tag", "construction_type")
    ):
        apply_classification_to_rule(row, row.category, row.content)

    dup_id, dup_score, _ = find_rule_duplicate(db, row.category, row.content)
    row.duplicate_of_id = dup_id
    row.duplicate_score = dup_score

    db.add(row)
    db.flush()
    write_audit(
        db,
        entity_type="pending_rule",
        entity_id=row.id,
        action="create",
        user_id=user.id,
        payload={"category": row.category, "content": row.content[:200]},
    )
    db.commit()
    db.refresh(row)
    return pending_rule_out(db, row)


@router.patch("/rules/{row_id}", response_model=PendingRuleOut)
def patch_pending_rule(row_id: str, body: PendingRulePatch, db: DbSession, user: RequireWorker):
    row = db.get(PendingRule, row_id)
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    data = body.model_dump(exclude_unset=True)
    _validate_rule_taxonomy(data)
    for k, v in data.items():
        setattr(row, k, v)
    _maybe_mark_modified(row, data, _RULE_CONTENT_FIELDS)
    if "content" in data or "category" in data:
        dup_id, dup_score, _ = find_rule_duplicate(db, row.category, row.content)
        row.duplicate_of_id = dup_id
        row.duplicate_score = dup_score
    if row.category == "grammar":
        if any(k in data for k in ("grammar_domain", "pos_tag", "construction_type", "content", "category")):
            if not any(k in data for k in ("grammar_domain", "pos_tag", "construction_type")):
                apply_classification_to_rule(row, row.category, row.content)
    if any(k in data for k in ("source_page", "source_page_end", "source_excerpt")):
        row.provenance_status = "manual"
    db.commit()
    db.refresh(row)
    return pending_rule_out(db, row)


@router.post("/rules/bulk")
def bulk_rules(body: BulkStatusRequest, db: DbSession, user: RequireWorker):
    updated = 0
    for row in db.query(PendingRule).filter(PendingRule.id.in_(body.ids)).all():
        row.status = body.status
        updated += 1
    db.commit()
    return {"updated": updated}


@router.get("/catawba", response_model=List[PendingCatawbaOut])
def list_pending_catawba(
    db: DbSession,
    user: RequireWorker,
    status: Optional[str] = Query(None),
    document_id: Optional[str] = Query(None),
):
    q = db.query(PendingCatawbaLexicon)
    if status:
        if status == "pending":
            q = q.filter(PendingCatawbaLexicon.status.in_(["pending", "modified"]))
        else:
            q = q.filter(PendingCatawbaLexicon.status == status)
    if document_id:
        q = q.filter(PendingCatawbaLexicon.source_document_id == document_id)
    return [pending_catawba_out(db, r) for r in q.order_by(PendingCatawbaLexicon.created_at.desc()).all()]


@router.get("/catawba/{row_id}/source-image")
def pending_catawba_source_image(row_id: str, db: DbSession, user: RequireWorker, context: int = Query(0, ge=0, le=3)):
    """PNG of the page-image strip this entry was read from (context widens it; 3 = whole page)."""
    from fastapi.responses import FileResponse

    from panel_api.services.source_image import SourceImageUnavailable, render_strip

    row = db.get(PendingCatawbaLexicon, row_id)
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    try:
        path = render_strip(db, row, context=context)
    except SourceImageUnavailable as e:
        raise HTTPException(status_code=404, detail=str(e))
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/catawba/dictionary", response_model=PendingCatawbaListResponse)
def list_catawba_dictionary(
    db: DbSession,
    status: str = Query("approved"),
    document_id: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=500),
    sort: str = Query("catawba"),
):
    """Paginated browse of Catawba lexicon for the Dictionary page (approved by default)."""
    query = db.query(PendingCatawbaLexicon)
    if status == "pending":
        query = query.filter(PendingCatawbaLexicon.status.in_(["pending", "modified"]))
    else:
        query = query.filter(PendingCatawbaLexicon.status == status)
    if document_id:
        query = query.filter(PendingCatawbaLexicon.source_document_id == document_id)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        query = query.filter(
            or_(
                PendingCatawbaLexicon.catawba.ilike(needle),
                PendingCatawbaLexicon.english.ilike(needle),
                PendingCatawbaLexicon.woccon_cited.ilike(needle),
            )
        )
    total = query.with_entities(func.count(PendingCatawbaLexicon.id)).scalar() or 0
    order_col = (
        PendingCatawbaLexicon.english
        if sort == "english"
        else PendingCatawbaLexicon.catawba
    )
    rows = (
        query.order_by(order_col.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return PendingCatawbaListResponse(
        items=[pending_catawba_out(db, r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/catawba/stats", response_model=PendingCatawbaStatsOut)
def pending_catawba_stats(db: DbSession):
    docs = (
        db.query(SourceDocument)
        .filter(SourceDocument.content_language == "catawba")
        .order_by(SourceDocument.title)
        .all()
    )
    sources: List[PendingCatawbaSourceOut] = []
    total_pending = total_approved = total_rejected = 0
    for doc in docs:
        pending = (
            db.query(PendingCatawbaLexicon)
            .filter(
                PendingCatawbaLexicon.source_document_id == doc.id,
                PendingCatawbaLexicon.status.in_(["pending", "modified"]),
            )
            .count()
        )
        approved = (
            db.query(PendingCatawbaLexicon)
            .filter(PendingCatawbaLexicon.source_document_id == doc.id, PendingCatawbaLexicon.status == "approved")
            .count()
        )
        rejected = (
            db.query(PendingCatawbaLexicon)
            .filter(PendingCatawbaLexicon.source_document_id == doc.id, PendingCatawbaLexicon.status == "rejected")
            .count()
        )
        staging_counts = counts_from_staging_file(doc.staging_path) or {}
        total_pending += pending
        total_approved += approved
        total_rejected += rejected
        sources.append(
            PendingCatawbaSourceOut(
                document_id=doc.id,
                title=doc.title,
                staging_path=doc.staging_path,
                short_title=doc.short_title,
                year=doc.year,
                pending_count=pending,
                approved_count=approved,
                rejected_count=rejected,
                staging_vocabulary=staging_counts.get("vocabulary", 0),
            )
        )
    return PendingCatawbaStatsOut(
        total_pending=total_pending,
        total_approved=total_approved,
        total_rejected=total_rejected,
        sources=sources,
        link_review=load_link_review_stats(),
    )


@router.patch("/catawba/{row_id}", response_model=PendingCatawbaOut)
def patch_pending_catawba(row_id: str, body: PendingCatawbaPatch, db: DbSession, user: RequireWorker):
    row = db.get(PendingCatawbaLexicon, row_id)
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    data = body.model_dump(exclude_unset=True)
    old_catawba, old_english = row.catawba, row.english
    for k, v in data.items():
        setattr(row, k, v)
    _maybe_mark_modified(row, data, _CATAWBA_CONTENT_FIELDS)
    if ("catawba" in data or "english" in data) and (row.catawba, row.english) != (old_catawba, old_english):
        # Keep staging JSON in step, or the next staging sync undoes the edit (docs/PAGE_REREAD.md).
        from panel_api.services.staging_sync import write_back_catawba_edit

        if row.catawba != old_catawba and not row.catawba_prev:
            row.catawba_prev = old_catawba
        row.verification_status = "reviewed"
        doc = db.get(SourceDocument, row.source_document_id) if row.source_document_id else None
        if doc is not None:
            write_back_catawba_edit(doc, old_catawba, old_english, row.catawba, row.english,
                                    reviewer=getattr(user, "email", None))
    if any(k in data for k in ("source_page", "source_page_end", "source_excerpt")):
        row.provenance_status = "manual"
    db.commit()
    db.refresh(row)
    return pending_catawba_out(db, row)


@router.post("/catawba/bulk")
def bulk_catawba(body: BulkStatusRequest, db: DbSession, user: RequireWorker):
    if body.all_pending:
        q = db.query(PendingCatawbaLexicon).filter(
            PendingCatawbaLexicon.status.in_(["pending", "modified"])
        )
        if body.document_id:
            q = q.filter(PendingCatawbaLexicon.source_document_id == body.document_id)
        rows = q.all()
    elif body.ids:
        rows = db.query(PendingCatawbaLexicon).filter(PendingCatawbaLexicon.id.in_(body.ids)).all()
    else:
        raise HTTPException(status_code=400, detail="Provide ids or set all_pending=true")
    updated = 0
    for row in rows:
        row.status = body.status
        updated += 1
    db.commit()
    return {"updated": updated}


@router.get("/comparative-links", response_model=List[ComparativeLinkOut])
def list_comparative_links(
    user: RequireWorker,
    type: Optional[str] = Query(None, alias="type"),
    status: Optional[str] = Query(None),
):
    items = comparative_links.load_queue_items()
    if type:
        items = [i for i in items if i["item_type"] == type]
    if status == "open":
        items = [i for i in items if i["status"] == "open"]
    elif status == "resolved":
        items = [i for i in items if i["status"] == "resolved"]
    return items


@router.get("/comparative-links/stats", response_model=ComparativeLinkStatsOut)
def comparative_links_stats(user: RequireWorker):
    return comparative_links.load_stats()


@router.patch("/comparative-links/{item_key}", response_model=ComparativeLinkOut)
def patch_comparative_link(item_key: str, body: ComparativeLinkDecisionPatch, user: RequireWorker):
    try:
        result = comparative_links.save_decision(
            item_key,
            body.decision,
            reviewer_note=body.reviewer_note,
            same_word_confirmed=bool(body.same_word_confirmed),
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="Not found")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return result


@router.get("/catawba-grammar", response_model=List[CatawbaGrammarDraftOut])
def list_catawba_grammar_drafts(
    user: RequireWorker,
    status: Optional[str] = Query("pending"),
):
    """Comparative linguistics drafts — never Woccon Commit."""
    return catawba_grammar_svc.list_drafts(status=status or "pending")


@router.get("/catawba-grammar/stats", response_model=CatawbaGrammarStatsOut)
def catawba_grammar_stats(user: RequireWorker):
    return catawba_grammar_svc.grammar_stats()


@router.patch("/catawba-grammar/{draft_id}", response_model=CatawbaGrammarDraftOut)
def patch_catawba_grammar_draft(draft_id: str, body: CatawbaGrammarDraftPatch, user: RequireWorker):
    try:
        return catawba_grammar_svc.decide_draft(
            draft_id,
            body.decision,
            reviewer_note=body.reviewer_note,
            payload=body.payload,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="Not found")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
