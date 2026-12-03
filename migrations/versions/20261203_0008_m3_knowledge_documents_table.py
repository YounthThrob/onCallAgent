"""M3: create knowledge_documents table

Revision ID: 20261203_0008
Revises: 20261203_0007
Create Date: 2026-12-03
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261203_0008"
down_revision: Union[str, None] = "20261203_0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "knowledge_documents",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(length=36),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("filename", sa.String(length=256), nullable=False),
        sa.Column("service_name", sa.String(length=128), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("content_text", sa.Text(), nullable=False),
        sa.Column("chunk_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "tenant_id",
            "filename",
            "content_hash",
            name="uq_knowledge_docs_tenant_file_hash",
        ),
    )
    op.create_index("ix_knowledge_docs_tenant_id", "knowledge_documents", ["tenant_id"])
    op.create_index("ix_knowledge_docs_tenant_status", "knowledge_documents", ["tenant_id", "status"])


def downgrade() -> None:
    op.drop_table("knowledge_documents")
