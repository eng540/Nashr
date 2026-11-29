"""Phase 2: stored typed knowledge units over imported source items, and relations between them.
Additive only: two new tables, no existing table altered or read. Review-only until the owner approves running it
(isolated temporary PostgreSQL proof only, never the live database). Retention: units are knowledge. Their item FK is RESTRICT, so an item (or its registration) that still has units cannot be deleted by accident; the declared source policy is that items missing upstream are kept and marked, never deleted (no delete route exists). Downgrade drops both tables.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg
revision = '0091_source_units'
down_revision = '0090_source_registrations'
branch_labels = None
depends_on = None

KINDS = ('supports', 'contradicts', 'extends', 'duplicates', 'answers', 'derived_from')


def upgrade():
    op.create_table('source_units',
        sa.Column('id', pg.UUID(as_uuid=True), primary_key=True),
        sa.Column('item_id', pg.UUID(as_uuid=True), sa.ForeignKey('source_items.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('unit_type', sa.String(41), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('span_start', sa.Integer(), nullable=False),
        sa.Column('span_end', sa.Integer(), nullable=False),
        sa.Column('item_sha256', sa.String(64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint('span_start >= 0 AND span_end > span_start', name='ck_source_units_span'),
        sa.UniqueConstraint('item_id', 'unit_type', 'span_start', 'span_end', name='uq_source_units_item_type_span'))
    op.create_index('ix_source_units_item_id', 'source_units', ['item_id'])
    op.create_table('source_unit_relations',
        sa.Column('id', pg.UUID(as_uuid=True), primary_key=True),
        sa.Column('from_unit_id', pg.UUID(as_uuid=True), sa.ForeignKey('source_units.id', ondelete='CASCADE'), nullable=False),
        sa.Column('to_unit_id', pg.UUID(as_uuid=True), sa.ForeignKey('source_units.id', ondelete='CASCADE'), nullable=False),
        sa.Column('kind', sa.String(20), nullable=False),
        sa.Column('cross_source', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint('from_unit_id <> to_unit_id', name='ck_source_unit_relations_not_self'),
        sa.CheckConstraint("kind IN (" + ",".join(f"'{k}'" for k in KINDS) + ")", name='ck_source_unit_relations_kind'),
        sa.UniqueConstraint('from_unit_id', 'to_unit_id', 'kind', name='uq_source_unit_relation'))
    op.create_index('ix_source_unit_relations_to', 'source_unit_relations', ['to_unit_id'])


def downgrade():
    op.drop_index('ix_source_unit_relations_to', table_name='source_unit_relations')
    op.drop_table('source_unit_relations')
    op.drop_index('ix_source_units_item_id', table_name='source_units')
    op.drop_table('source_units')
