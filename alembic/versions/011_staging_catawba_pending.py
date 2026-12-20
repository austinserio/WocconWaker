"""staging path and pending catawba lexicon

Revision ID: 011_staging_catawba_pending
Revises: 010_content_language
Create Date: 2026-08-02

"""
from alembic import op
import sqlalchemy as sa

revision = "011_staging_catawba_pending"
down_revision = "010_content_language"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("source_documents", sa.Column("staging_path", sa.String(1024), nullable=True))
    op.create_index("ix_source_documents_staging_path", "source_documents", ["staging_path"])

    op.create_table(
        "pending_catawba_lexicon",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("source_document_id", sa.String(36), sa.ForeignKey("source_documents.id"), nullable=True),
        sa.Column("catawba", sa.String(512), nullable=False),
        sa.Column("english", sa.String(1024), nullable=False),
        sa.Column("pos", sa.String(64), server_default="unknown", nullable=False),
        sa.Column("woccon_cited", sa.String(512), nullable=True),
        sa.Column("source_url", sa.String(1024), nullable=True),
        sa.Column("status", sa.String(32), server_default="pending", nullable=False),
        sa.Column("reviewer_notes", sa.Text(), nullable=True),
        sa.Column("source_page", sa.Integer(), nullable=True),
        sa.Column("source_page_end", sa.Integer(), nullable=True),
        sa.Column("source_excerpt", sa.Text(), nullable=True),
        sa.Column("source_chunk_index", sa.Integer(), nullable=True),
        sa.Column("provenance_status", sa.String(16), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_pending_catawba_lexicon_source_document_id",
        "pending_catawba_lexicon",
        ["source_document_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_pending_catawba_lexicon_source_document_id", table_name="pending_catawba_lexicon")
    op.drop_table("pending_catawba_lexicon")
    op.drop_index("ix_source_documents_staging_path", table_name="source_documents")
    op.drop_column("source_documents", "staging_path")
