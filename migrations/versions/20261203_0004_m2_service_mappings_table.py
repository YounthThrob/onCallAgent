"""M2: create service_mappings table (Service Registry Lite)

Revision ID: 20261203_0004
Revises: 20261203_0003
Create Date: 2026-12-03
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261203_0004"
down_revision: Union[str, None] = "20261203_0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "service_mappings",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(length=36),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("service_name", sa.String(length=128), nullable=False),
        sa.Column("environment", sa.String(length=64), nullable=False),
        sa.Column("prometheus_label_selectors", sa.JSON(), nullable=False),
        sa.Column("cls_region", sa.String(length=64), nullable=False),
        sa.Column("cls_logset_id", sa.String(length=128), nullable=False),
        sa.Column("cls_topic_id", sa.String(length=128), nullable=False),
        sa.Column("cls_query_template", sa.Text(), nullable=False),
        sa.Column("contact_group_id", sa.String(length=36), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "tenant_id",
            "service_name",
            "environment",
            name="uq_service_mappings_tenant_svc_env",
        ),
    )
    op.create_index("ix_service_mappings_tenant_id", "service_mappings", ["tenant_id"])
    op.create_index(
        "ix_service_mappings_tenant_enabled",
        "service_mappings",
        ["tenant_id", "enabled"],
    )


def downgrade() -> None:
    op.drop_table("service_mappings")
