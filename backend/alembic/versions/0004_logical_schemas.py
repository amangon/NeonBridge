"""Add logical_tables table for unified logical schema management.

Revision ID: 0004_logical_schemas
Revises: 0003_distribution_and_idempotency
Create Date: 2026-12-31
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004_logical_schemas"
down_revision: Union[str, None] = "0003_distribution_and_idempotency"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "logical_tables",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("table_name", sa.String(128), nullable=False),
        sa.Column("description", sa.String(400), nullable=False, server_default=""),
        sa.Column("primary_key_column", sa.String(128), nullable=False, server_default="id"),
        sa.Column("shard_key_column", sa.String(128), nullable=False, server_default="org_id"),
        sa.Column("columns_json", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "table_name", name="uq_user_logical_table_name"),
    )
    op.create_index("ix_logical_tables_user_id", "logical_tables", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_logical_tables_user_id", table_name="logical_tables")
    op.drop_table("logical_tables")
