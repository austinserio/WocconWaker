"""page re-reading columns on pending catawba lexicon

Revision ID: 012_catawba_verification
Revises: 011_staging_catawba_pending
Create Date: 2026-12-20

"""
from alembic import op
import sqlalchemy as sa

revision = "012_catawba_verification"
down_revision = "011_staging_catawba_pending"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("pending_catawba_lexicon", sa.Column("catawba_prev", sa.String(512), nullable=True))
    op.add_column("pending_catawba_lexicon", sa.Column("verification_status", sa.String(32), nullable=True))
    op.add_column("pending_catawba_lexicon", sa.Column("source_image", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("pending_catawba_lexicon", "source_image")
    op.drop_column("pending_catawba_lexicon", "verification_status")
    op.drop_column("pending_catawba_lexicon", "catawba_prev")
