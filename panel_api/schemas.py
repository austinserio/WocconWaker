"""Pydantic schemas for panel API."""
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: "UserOut"


VALID_ROLES = frozenset({"admin", "worker", "member"})


class UserOut(BaseModel):
    id: str
    email: str
    role: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    display_name: str
    is_active: bool = True
    created_at: datetime


class LoginRequest(BaseModel):
    email: str
    password: str


class ProfilePatchRequest(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None


class UserInviteCreate(BaseModel):
    email: str
    role: str = "worker"

    @field_validator("role")
    @classmethod
    def valid_role(cls, v: str) -> str:
        if v not in VALID_ROLES:
            raise ValueError("Invalid role")
        return v


class UserInviteOut(BaseModel):
    id: str
    email: str
    role: str
    expires_at: datetime
    accepted_at: Optional[datetime] = None
    created_at: datetime
    invite_url: Optional[str] = None

    class Config:
        from_attributes = True


class UsersListResponse(BaseModel):
    users: List[UserOut]
    invitations: List[UserInviteOut]
    email_mode: str = "log"
    email_delivery_configured: bool = False


class UserRolePatch(BaseModel):
    role: str

    @field_validator("role")
    @classmethod
    def valid_role(cls, v: str) -> str:
        if v not in VALID_ROLES:
            raise ValueError("Invalid role")
        return v


class InvitePreviewOut(BaseModel):
    email: str
    role: str


class InviteAcceptRequest(BaseModel):
    token: str
    first_name: str = Field(min_length=1, max_length=128)
    last_name: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=8, max_length=128)


class ForgotPasswordRequest(BaseModel):
    email: str


class ResetPasswordRequest(BaseModel):
    token: str
    password: str = Field(min_length=8, max_length=128)


class MessageResponse(BaseModel):
    detail: str


class SourceDocumentOut(BaseModel):
    id: str
    title: str
    source_type: str
    mime_type: Optional[str] = None
    source_url: Optional[str] = None
    status: str
    error_message: Optional[str] = None
    created_at: datetime
    counts: Optional[dict] = None
    short_title: Optional[str] = None
    authors: Optional[str] = None
    year: Optional[str] = None
    pub_title: Optional[str] = None
    container_title: Optional[str] = None
    publisher: Optional[str] = None
    place: Optional[str] = None
    citation_text: Optional[str] = None
    is_seed: bool = False
    is_vocab_base: bool = False
    progress_pct: Optional[int] = None
    progress_message: Optional[str] = None
    text_extraction_method: Optional[str] = None
    extraction_focus: Optional[str] = "general"
    grammar_lineage: Optional[str] = None
    content_language: Optional[str] = "woccon"
    staging_path: Optional[str] = None
    has_pdf: bool = False
    has_staging: bool = False
    work_group_key: Optional[str] = None
    work_group_label: Optional[str] = None
    merged_sources: Optional[List["MergedSourceOut"]] = None

    class Config:
        from_attributes = True


class MergedSourceOut(BaseModel):
    """Alternate scan of the same work, nested under the primary library entry."""
    id: str
    title: str
    source_type: str
    source_url: Optional[str] = None
    status: str
    error_message: Optional[str] = None
    created_at: datetime
    counts: Optional[dict] = None
    short_title: Optional[str] = None
    year: Optional[str] = None
    text_extraction_method: Optional[str] = None
    extraction_focus: Optional[str] = "general"
    grammar_lineage: Optional[str] = None
    progress_pct: Optional[int] = None
    progress_message: Optional[str] = None

    class Config:
        from_attributes = True


class SourceDocumentPatch(BaseModel):
    title: Optional[str] = None
    short_title: Optional[str] = None
    authors: Optional[str] = None
    year: Optional[str] = None
    pub_title: Optional[str] = None
    container_title: Optional[str] = None
    publisher: Optional[str] = None
    place: Optional[str] = None
    citation_text: Optional[str] = None


class CitationOut(BaseModel):
    short: str
    full: str
    page: Optional[int] = None
    page_end: Optional[int] = None
    excerpt: Optional[str] = None
    provenance_status: Optional[str] = None
    document_id: Optional[str] = None
    document_title: Optional[str] = None
    source_url: Optional[str] = None
    file_url: Optional[str] = None


class BaseMatchPreview(BaseModel):
    id: str
    woccon: str
    english: str
    score: Optional[float] = None
    method: Optional[str] = None


class DuplicateMatchPreview(BaseModel):
    id: str
    match_type: str  # canonical | pending
    woccon: Optional[str] = None
    english: Optional[str] = None
    pos: Optional[str] = None
    pronunciation: Optional[str] = None
    pronunciation_audio_url: Optional[str] = None
    teaching_unit: Optional[str] = None
    word_class: Optional[str] = None
    lesson_band: Optional[str] = None
    category: Optional[str] = None
    content: Optional[str] = None
    status: Optional[str] = None
    source_url: Optional[str] = None
    source_page: Optional[int] = None
    source_page_end: Optional[int] = None
    source_excerpt: Optional[str] = None
    provenance_status: Optional[str] = None
    citation: Optional[CitationOut] = None


class PendingLexiconOut(BaseModel):
    id: str
    source_document_id: Optional[str] = None
    woccon: str
    english: str
    pos: str
    pronunciation: Optional[str] = None
    pronunciation_audio_url: Optional[str] = None
    source_url: Optional[str] = None
    status: str
    reviewer_notes: Optional[str] = None
    duplicate_of_id: Optional[str] = None
    duplicate_score: Optional[float] = None
    duplicate_match: Optional[DuplicateMatchPreview] = None
    base_entry_id: Optional[str] = None
    base_match_score: Optional[float] = None
    base_match_method: Optional[str] = None
    match_status: Optional[str] = None
    base_match: Optional[BaseMatchPreview] = None
    teaching_unit: Optional[str] = None
    word_class: Optional[str] = None
    lesson_band: Optional[str] = None
    source_page: Optional[int] = None
    source_page_end: Optional[int] = None
    source_excerpt: Optional[str] = None
    provenance_status: Optional[str] = None
    citation: Optional[CitationOut] = None
    created_at: datetime

    class Config:
        from_attributes = True


class PendingLexiconCreate(BaseModel):
    woccon: str
    english: str
    pos: str = "unknown"
    pronunciation: Optional[str] = None
    teaching_unit: Optional[str] = None
    word_class: Optional[str] = None
    lesson_band: Optional[str] = None
    source_document_id: Optional[str] = None
    source_page: Optional[int] = None
    source_page_end: Optional[int] = None
    source_excerpt: Optional[str] = None
    reviewer_notes: Optional[str] = None

    @field_validator("woccon", "english")
    @classmethod
    def strip_required(cls, v: str) -> str:
        s = (v or "").strip()
        if not s:
            raise ValueError("must not be empty")
        return s


class PendingLexiconPatch(BaseModel):
    woccon: Optional[str] = None
    english: Optional[str] = None
    pos: Optional[str] = None
    pronunciation: Optional[str] = None
    status: Optional[str] = None
    reviewer_notes: Optional[str] = None
    teaching_unit: Optional[str] = None
    word_class: Optional[str] = None
    lesson_band: Optional[str] = None
    source_page: Optional[int] = None
    source_page_end: Optional[int] = None
    source_excerpt: Optional[str] = None
    provenance_status: Optional[str] = None


class PendingRuleOut(BaseModel):
    id: str
    source_document_id: Optional[str] = None
    category: str
    content: str
    source_url: Optional[str] = None
    status: str
    reviewer_notes: Optional[str] = None
    duplicate_of_id: Optional[str] = None
    duplicate_score: Optional[float] = None
    duplicate_match: Optional[DuplicateMatchPreview] = None
    grammar_domain: Optional[str] = None
    pos_tag: Optional[str] = None
    construction_type: Optional[str] = None
    grammar_lineage: Optional[str] = None
    rule_kind: Optional[str] = None
    correspondence_status: Optional[str] = None
    source_page: Optional[int] = None
    source_page_end: Optional[int] = None
    source_excerpt: Optional[str] = None
    provenance_status: Optional[str] = None
    citation: Optional[CitationOut] = None
    created_at: datetime

    class Config:
        from_attributes = True


class PendingRuleCreate(BaseModel):
    category: str
    content: str
    source_document_id: Optional[str] = None
    grammar_domain: Optional[str] = None
    pos_tag: Optional[str] = None
    construction_type: Optional[str] = None
    source_page: Optional[int] = None
    source_page_end: Optional[int] = None
    source_excerpt: Optional[str] = None
    reviewer_notes: Optional[str] = None

    @field_validator("category")
    @classmethod
    def valid_category(cls, v: str) -> str:
        s = (v or "").strip().lower()
        if s not in ("grammar", "pronunciation", "cultural"):
            raise ValueError("category must be grammar, pronunciation, or cultural")
        return s

    @field_validator("content")
    @classmethod
    def strip_content(cls, v: str) -> str:
        s = (v or "").strip()
        if not s:
            raise ValueError("content must not be empty")
        return s


class PendingRulePatch(BaseModel):
    content: Optional[str] = None
    category: Optional[str] = None
    status: Optional[str] = None
    reviewer_notes: Optional[str] = None
    grammar_domain: Optional[str] = None
    pos_tag: Optional[str] = None
    construction_type: Optional[str] = None
    source_page: Optional[int] = None
    source_page_end: Optional[int] = None
    source_excerpt: Optional[str] = None
    provenance_status: Optional[str] = None


class BulkStatusRequest(BaseModel):
    ids: List[str] = []
    status: str
    all_pending: bool = False
    document_id: Optional[str] = None


class PendingCatawbaOut(BaseModel):
    id: str
    source_document_id: Optional[str] = None
    catawba: str
    english: str
    pos: str
    woccon_cited: Optional[str] = None
    source_url: Optional[str] = None
    status: str
    reviewer_notes: Optional[str] = None
    source_page: Optional[int] = None
    source_page_end: Optional[int] = None
    source_excerpt: Optional[str] = None
    provenance_status: Optional[str] = None
    catawba_prev: Optional[str] = None
    verification_status: Optional[str] = None
    source_image: Optional[dict] = None
    citation: Optional[CitationOut] = None
    created_at: datetime

    @field_validator("source_image", mode="before")
    @classmethod
    def _parse_source_image(cls, v):
        if isinstance(v, str):
            import json

            try:
                return json.loads(v)
            except ValueError:
                return None
        return v

    class Config:
        from_attributes = True


class PendingCatawbaPatch(BaseModel):
    catawba: Optional[str] = None
    english: Optional[str] = None
    pos: Optional[str] = None
    woccon_cited: Optional[str] = None
    status: Optional[str] = None
    reviewer_notes: Optional[str] = None
    source_page: Optional[int] = None
    source_page_end: Optional[int] = None
    source_excerpt: Optional[str] = None
    provenance_status: Optional[str] = None


class PendingCatawbaSourceOut(BaseModel):
    document_id: str
    title: str
    staging_path: Optional[str] = None
    short_title: Optional[str] = None
    year: Optional[str] = None
    pending_count: int = 0
    approved_count: int = 0
    rejected_count: int = 0
    staging_vocabulary: int = 0


class PendingCatawbaStatsOut(BaseModel):
    total_pending: int
    total_approved: int
    total_rejected: int
    sources: List[PendingCatawbaSourceOut]
    link_review: Optional[dict] = None


class PendingCatawbaListResponse(BaseModel):
    items: List[PendingCatawbaOut]
    total: int
    page: int
    page_size: int


class SameWordPrefixWarningOut(BaseModel):
    detected: bool = True
    form_a_prefix: Optional[str] = None
    form_b_prefix: Optional[str] = None
    form_a_label: Optional[str] = None
    form_b_label: Optional[str] = None
    stem_similarity: Optional[float] = None
    message: Optional[str] = None


class SameWordPosWarningOut(BaseModel):
    detected: bool = True
    woccon_pos: Optional[str] = None
    staging_pos: Optional[str] = None
    message: Optional[str] = None


class SameWordCheckOut(BaseModel):
    form_similarity: float
    comparison: Optional[str] = None
    woccon_staging_similarity: Optional[float] = None
    rudes_staging_similarity: Optional[float] = None
    prefix_warning: Optional[SameWordPrefixWarningOut] = None
    pos_warning: Optional[SameWordPosWarningOut] = None
    woccon_pos: Optional[str] = None
    staging_pos: Optional[str] = None
    gloss_only_risk: bool = False
    source_gloss: Optional[str] = None
    source_excerpt: Optional[str] = None
    review_prompt: str
    same_word_confidence: str


class ComparativeLinkOut(BaseModel):
    item_key: str
    item_type: str
    gloss: str
    woccon: Optional[str] = None
    lawson_form: Optional[str] = None
    woccon_reconstituted: Optional[str] = None
    rudes_catawba: Optional[str] = None
    staging_catawba: Optional[str] = None
    woccon_pos: Optional[str] = None
    catawba_pos: Optional[str] = None
    pos_clash: Optional[bool] = None
    recommended_action: Optional[str] = None
    source: Optional[str] = None
    source_path: Optional[str] = None
    seed_id: Optional[str] = None
    match_kind: Optional[str] = None
    form_similarity: Optional[float] = None
    confidence: Optional[str] = None
    action: Optional[str] = None
    rudes_appendix: Optional[int] = None
    evidence_tier: Optional[str] = None
    priority: Optional[int] = None
    decision: Optional[str] = None
    reviewer_note: Optional[str] = None
    decided_at: Optional[str] = None
    status: str
    same_word_check: Optional[SameWordCheckOut] = None
    seed_apply: Optional[dict] = None
    seed_pool_size: Optional[int] = None


class ComparativeLinkStatsOut(BaseModel):
    total: int
    open: int
    resolved: int
    generated_at: Optional[str] = None
    instructions: Optional[str] = None
    queue_path: Optional[str] = None
    by_type: dict
    same_word: Optional[dict] = None
    seed_pool_size: Optional[int] = None
    panel_decisions_applied_at: Optional[str] = None


class ComparativeLinkDecisionPatch(BaseModel):
    decision: str
    reviewer_note: Optional[str] = None
    same_word_confirmed: Optional[bool] = None


class CatawbaGrammarDraftOut(BaseModel):
    id: str
    draft_type: str
    status: str
    confidence: Optional[str] = None
    source_path: Optional[str] = None
    source_excerpt: Optional[str] = None
    payload: dict = Field(default_factory=dict)
    reviewer_note: Optional[str] = None
    created_at: Optional[str] = None
    decided_at: Optional[str] = None


class CatawbaGrammarDraftPatch(BaseModel):
    decision: str  # approved | rejected
    reviewer_note: Optional[str] = None
    payload: Optional[dict] = None


class CatawbaGrammarStatsOut(BaseModel):
    pending: int
    approved_morphemes: int
    approved_compounds: int
    approved_senses: int


class StagingSyncResponse(BaseModel):
    documents_registered: int
    documents_updated: int
    catawba_pending_imported: int
    catawba_sources: int
    woccon_sources: int
    context_sources: int
    errors: List[str] = Field(default_factory=list)


class CanonicalRuleOut(BaseModel):
    id: str
    category: str
    content: str
    source_url: Optional[str] = None
    sort_order: int
    grammar_domain: Optional[str] = None
    pos_tag: Optional[str] = None
    construction_type: Optional[str] = None
    grammar_lineage: Optional[str] = None
    rule_kind: Optional[str] = None
    correspondence_status: Optional[str] = None
    source_page: Optional[int] = None
    source_page_end: Optional[int] = None
    source_excerpt: Optional[str] = None
    provenance_status: Optional[str] = None
    citation: Optional[CitationOut] = None

    class Config:
        from_attributes = True


class RuleGroupOut(BaseModel):
    grammar_domain: str
    label: str
    count: int
    rules: List[CanonicalRuleOut]


class RuleReorderRequest(BaseModel):
    category: str
    ordered_ids: List[str]
    grammar_domain: Optional[str] = None


class CanonicalRulePatch(BaseModel):
    content: Optional[str] = None
    source_url: Optional[str] = None
    grammar_domain: Optional[str] = None
    pos_tag: Optional[str] = None
    construction_type: Optional[str] = None
    grammar_lineage: Optional[str] = None
    rule_kind: Optional[str] = None
    correspondence_status: Optional[str] = None
    source_page: Optional[int] = None
    source_page_end: Optional[int] = None
    source_excerpt: Optional[str] = None
    provenance_status: Optional[str] = None


class LinkBaseRequest(BaseModel):
    base_entry_id: str


class CanonicalLexiconOut(BaseModel):
    id: str
    woccon: str
    english: str
    pos: str
    pronunciation: Optional[str] = None
    pronunciation_audio_url: Optional[str] = None
    source: Optional[str] = None
    source_url: Optional[str] = None
    source_document_id: Optional[str] = None
    teaching_unit: Optional[str] = None
    word_class: Optional[str] = None
    lesson_band: Optional[str] = None
    source_page: Optional[int] = None
    source_page_end: Optional[int] = None
    source_excerpt: Optional[str] = None
    provenance_status: Optional[str] = None
    citation: Optional[CitationOut] = None
    is_base_entry: bool = False
    base_entry_id: Optional[str] = None
    base_match_score: Optional[float] = None
    base_match_method: Optional[str] = None
    variant_count: Optional[int] = None
    source_count: Optional[int] = None
    sort_order: Optional[int] = None

    class Config:
        from_attributes = True


class LexiconGroupOut(BaseModel):
    teaching_unit: str
    label: str
    count: int
    entries: List[CanonicalLexiconOut]


class CanonicalLexiconPatch(BaseModel):
    woccon: Optional[str] = None
    english: Optional[str] = None
    pos: Optional[str] = None
    pronunciation: Optional[str] = None
    source_url: Optional[str] = None
    teaching_unit: Optional[str] = None
    word_class: Optional[str] = None
    lesson_band: Optional[str] = None
    source_page: Optional[int] = None
    source_page_end: Optional[int] = None
    source_excerpt: Optional[str] = None
    provenance_status: Optional[str] = None


class LexiconListResponse(BaseModel):
    items: List[CanonicalLexiconOut]
    total: int
    page: int
    page_size: int


class DriveLinkRequest(BaseModel):
    drive_url: str
    title: Optional[str] = None
    extraction_focus: Optional[str] = "general"
    grammar_lineage: Optional[str] = None


class ReextractRequest(BaseModel):
    extraction_focus: Optional[str] = None
    grammar_lineage: Optional[str] = None


class ReextractResponse(BaseModel):
    document_id: str
    status: str
    counts: dict
    locators_merged: dict


class BackfillCitationsResponse(BaseModel):
    sources_found: int
    dry_run: bool = False
    results: list
    export_paths: Optional[dict] = None


class VocabBaseSyncResponse(BaseModel):
    imported: int
    updated: int
    total: int
    document_id: str
    pronunciation: Optional[dict] = None


class CommitResponse(BaseModel):
    lexicon_committed: int
    rules_committed: int
    export_paths: dict
    reload_summary: dict


class AuditLogOut(BaseModel):
    id: str
    entity_type: str
    entity_id: str
    action: str
    user_id: Optional[str] = None
    user_display: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class CognateRuleExampleOut(BaseModel):
    id: str
    correspondence_rule_id: str
    alignment: Optional[list] = None


class CognateSetOut(BaseModel):
    id: str
    gloss: str
    lawson_form: Optional[str] = None
    lawson_form_corrected: Optional[str] = None
    lawson_gloss: Optional[str] = None
    woccon_reconstituted: Optional[str] = None
    catawba_form: Optional[str] = None
    catawba_dialect: Optional[str] = None
    proto_siouan: Optional[str] = None
    evidence_tier: str
    rudes_appendix: int
    rudes_item: int
    citation_short: Optional[str] = None
    source_path: Optional[str] = None
    source_url: Optional[str] = None
    notes: Optional[str] = None
    canonical_lexicon_id: Optional[str] = None
    rule_examples: List[CognateRuleExampleOut] = []

    class Config:
        from_attributes = True


class CognateSetListResponse(BaseModel):
    items: List[CognateSetOut]
    total: int
    page: int
    page_size: int


class CorrespondenceRuleOut(BaseModel):
    id: str
    rule_kind: str
    lhs: Optional[str] = None
    rhs: Optional[str] = None
    environment: Optional[str] = None
    direction: Optional[str] = None
    correspondence_status: str
    grammar_lineage: Optional[str] = None
    source: str
    notes: Optional[str] = None
    provenance_text: Optional[str] = None
    example_cognate_ids: List[str] = []

    class Config:
        from_attributes = True


class CorrespondenceRuleListResponse(BaseModel):
    items: List[CorrespondenceRuleOut]
    total: int
    page: int
    page_size: int


class ComparativeImportResponse(BaseModel):
    correspondences: dict
    cognates: dict
