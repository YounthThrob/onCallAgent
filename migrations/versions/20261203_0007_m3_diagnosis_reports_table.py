"""M3: create diagnosis_reports table

Revision ID: 20261203_0007
Revises: 20261203_0006
Create Date: 2026-12-03
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261203_0007"
down_revision: Union[str, None] = "20261203_0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "diagnosis_reports",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column(
            "run_id",
            sa.String(length=36),
            sa.ForeignKey("diagnosis_runs.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "incident_id",
            sa.String(length=36),
            sa.ForeignKey("incidents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("structured_payload", sa.JSON(), nullable=False),
        sa.Column("markdown_content", sa.Text(), nullable=False),
        sa.Column("cited_evidence_ids", sa.JSON(), nullable=False),
        sa.Column("validation_passed", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("validation_warnings", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_diagnosis_reports_tenant_id", "diagnosis_reports", ["tenant_id"])
    op.create_index("ix_diagnosis_reports_tenant_run", "diagnosis_reports", ["tenant_id", "run_id"])


def downgrade() -> None:
    op.drop_table("diagnosis_reports")
