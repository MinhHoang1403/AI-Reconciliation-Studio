"""Cột đối soát người dùng chọn cho một cặp bảng (cột mã, cột tiền), áp dụng ở mọi lần chạy sau.

Revision ID: 0011
Revises: 0010
"""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "recon_settings",
        sa.Column(
            "left_table_id",
            sa.Uuid(),
            sa.ForeignKey("dataset_tables.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "right_table_id",
            sa.Uuid(),
            sa.ForeignKey("dataset_tables.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("choice", sa.JSON(), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_table("recon_settings")
