"""add shelf_cells table

Revision ID: c3d4e5f6a7b8
Revises: a1b2c3d4e5f6
Create Date: 2026-05-06 10:00:00.000000
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "c3d4e5f6a7b8"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "shelf_cells",
        sa.Column("id",      sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("z_level", sa.Integer(), nullable=False),
        sa.Column("x1_cm",   sa.Float(),   nullable=False),
        sa.Column("y1_cm",   sa.Float(),   nullable=False),
        sa.Column("x2_cm",   sa.Float(),   nullable=False),
        sa.Column("y2_cm",   sa.Float(),   nullable=False),
        sa.UniqueConstraint("z_level", "x1_cm", "y1_cm", name="uq_shelf_cell_position"),
    )
    op.create_index("ix_shelf_cells_z_level", "shelf_cells", ["z_level"])


def downgrade() -> None:
    op.drop_index("ix_shelf_cells_z_level", table_name="shelf_cells")
    op.drop_table("shelf_cells")
