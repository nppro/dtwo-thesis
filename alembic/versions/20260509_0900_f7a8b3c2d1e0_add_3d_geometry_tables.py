"""add_3d_geometry_tables

Revision ID: f7a8b3c2d1e0
Revises: a1b2c3d4e5f6
Create Date: 2026-05-09 09:00:00.000000+00:00

3D simulation phase — adds three tables that drive the Three.js scene and
route-replay visualisation:

  warehouse_zones  — 4 static zone polygons (floor regions)
  rack_geometry    — ~150 back-to-back rack pairs (seeded from aisle_segments)
  picker_routes    — per-waypoint picker trajectory (written by warehouse_env.py)

Geometry convention: all x,y in centimetres; z in centimetres (z_level × 100).
Do NOT modify the existing 13 tables.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f7a8b3c2d1e0'
down_revision: Union[str, None] = 'a1b2c3d4e5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ── TABLE: warehouse_zones ────────────────────────────────────────────────
    op.create_table(
        'warehouse_zones',
        sa.Column('id',            sa.Integer(),  autoincrement=True, nullable=False),
        sa.Column('zone_key',      sa.String(),   nullable=False),   # 'left_upper' | 'left_lower' | 'right_lower' | 'staging'
        sa.Column('display_name',  sa.String(),   nullable=False),
        sa.Column('x_min_cm',      sa.Float(),    nullable=False),
        sa.Column('x_max_cm',      sa.Float(),    nullable=False),
        sa.Column('y_min_cm',      sa.Float(),    nullable=False),
        sa.Column('y_max_cm',      sa.Float(),    nullable=False),
        sa.Column('display_color', sa.String(),   nullable=False),   # hex color string
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('zone_key', name='uq_warehouse_zones_zone_key'),
    )

    # ── TABLE: rack_geometry ──────────────────────────────────────────────────
    op.create_table(
        'rack_geometry',
        sa.Column('id',          sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('rack_id',     sa.String(),  nullable=False),   # 'rack_A-24_B-23_y0'
        sa.Column('front_label', sa.String(),  nullable=False),   # aisle_segment front face
        sa.Column('back_label',  sa.String(),  nullable=False),   # aisle_segment back face
        sa.Column('zone_key',    sa.String(),  nullable=True),    # FK → warehouse_zones
        sa.Column('x_center_cm', sa.Float(),   nullable=False),
        sa.Column('y_front_cm',  sa.Float(),   nullable=False),
        sa.Column('y_back_cm',   sa.Float(),   nullable=False),
        sa.Column('y_center_cm', sa.Float(),   nullable=False),
        sa.Column('x_span_cm',   sa.Float(),   nullable=False),
        sa.Column('depth_cm',    sa.Float(),   nullable=False, server_default='32.0'),
        sa.Column('height_cm',   sa.Float(),   nullable=False, server_default='400.0'),
        sa.Column('shelf_count', sa.Integer(), nullable=False, server_default='4'),
        sa.Column('block',       sa.String(),  nullable=False),   # 'left' | 'right'
        sa.ForeignKeyConstraint(
            ['zone_key'], ['warehouse_zones.zone_key'],
            name='fk_rack_geometry_zone_key',
        ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('rack_id', name='uq_rack_geometry_rack_id'),
    )

    # ── TABLE: picker_routes ──────────────────────────────────────────────────
    op.create_table(
        'picker_routes',
        sa.Column('id',                sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('simulation_run_id', sa.Integer(), nullable=False),
        sa.Column('operator_id',       sa.Integer(), nullable=False),
        sa.Column('waypoint_order',    sa.Integer(), nullable=False),
        sa.Column('x_cm',              sa.Float(),   nullable=False),
        sa.Column('y_cm',              sa.Float(),   nullable=False),
        sa.Column('z_cm',              sa.Float(),   nullable=False, server_default='0.0'),
        sa.Column('sim_time_s',        sa.Float(),   nullable=False),
        sa.Column('event_type',        sa.String(),  nullable=True),  # 'depart'|'arrive'|'pick'|'blocked'|'resume'
        sa.ForeignKeyConstraint(
            ['simulation_run_id'], ['simulation_runs.id'],
            name='fk_picker_routes_simulation_run_id',
            ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['operator_id'], ['operators.id'],
            name='fk_picker_routes_operator_id',
        ),
        sa.PrimaryKeyConstraint('id'),
    )

    # Index on (simulation_run_id, operator_id, waypoint_order) for route queries
    op.create_index(
        'ix_picker_routes_run_op_order',
        'picker_routes',
        ['simulation_run_id', 'operator_id', 'waypoint_order'],
    )


def downgrade() -> None:
    op.drop_index('ix_picker_routes_run_op_order', table_name='picker_routes')
    op.drop_table('picker_routes')
    op.drop_table('rack_geometry')
    op.drop_table('warehouse_zones')
