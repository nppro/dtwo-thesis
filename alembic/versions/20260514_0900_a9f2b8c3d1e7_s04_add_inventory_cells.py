"""s04_add_inventory_cells

Revision ID: a9f2b8c3d1e7
Revises: e083b7ef3847
Create Date: 2026-05-14 09:00:00.000000+00:00

Adds the inventory_cells table — the source of truth for which SKU is assigned
to each storage location under each storage policy (class_based | random) and
each of the 18 simulation scenarios.  Seeded by scripts/seed_inventory.py.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a9f2b8c3d1e7'
down_revision: Union[str, None] = 'e083b7ef3847'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'inventory_cells',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        # Where
        sa.Column('location_id', sa.Integer(), nullable=False),
        sa.Column('rack_id', sa.String(), nullable=True),
        # What
        sa.Column('sku', sa.String(), nullable=False),
        sa.Column('quantity', sa.Float(), nullable=False),
        sa.Column('z_level', sa.Integer(), nullable=False),
        sa.Column('is_front', sa.Boolean(), nullable=False),
        # Scenario
        sa.Column('scenario_index', sa.Integer(), nullable=False),
        sa.Column('storage_type', sa.String(), nullable=False),
        sa.Column('abc_class', sa.String(), nullable=True),
        # State
        sa.Column('status', sa.String(), nullable=False, server_default='stored'),
        # Optional metadata
        sa.Column('weight_kg', sa.Float(), nullable=True),
        sa.Column('batch_id', sa.String(), nullable=True),
        # Constraints
        sa.ForeignKeyConstraint(
            ['location_id'], ['storage_locations.id'],
            name=op.f('fk_inventory_cells_location_id_storage_locations'),
        ),
        sa.ForeignKeyConstraint(
            ['rack_id'], ['rack_geometry.rack_id'],
            name=op.f('fk_inventory_cells_rack_id_rack_geometry'),
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_inventory_cells')),
        sa.UniqueConstraint(
            'location_id', 'scenario_index', 'storage_type',
            name='uq_inventory_cells_location_scenario_type',
        ),
    )
    op.create_index(
        'ix_inventory_cells_location_id',
        'inventory_cells', ['location_id'], unique=False,
    )
    op.create_index(
        'ix_inventory_cells_rack_id',
        'inventory_cells', ['rack_id'], unique=False,
    )
    op.create_index(
        'ix_inventory_cells_sku',
        'inventory_cells', ['sku'], unique=False,
    )
    op.create_index(
        'ix_inventory_cells_storage_type_scenario',
        'inventory_cells', ['storage_type', 'scenario_index'], unique=False,
    )


def downgrade() -> None:
    op.drop_index('ix_inventory_cells_storage_type_scenario', table_name='inventory_cells')
    op.drop_index('ix_inventory_cells_sku',                   table_name='inventory_cells')
    op.drop_index('ix_inventory_cells_rack_id',               table_name='inventory_cells')
    op.drop_index('ix_inventory_cells_location_id',           table_name='inventory_cells')
    op.drop_table('inventory_cells')
