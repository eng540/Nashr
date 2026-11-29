"""Phase 1 source registrations and imported items. Additive only: two new tables.

Review-only until the owner approves running migrations. Rollback: downgrade
drops both tables (no existing table is altered or read).
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg
revision='0090_source_registrations'
down_revision='0089_nashr_agent_tasks'
branch_labels=None
depends_on=None

def upgrade():
    op.create_table('source_registrations',
        sa.Column('id',pg.UUID(as_uuid=True),primary_key=True),
        sa.Column('connector_kind',sa.String(40),nullable=False),
        sa.Column('locator',sa.String(2000),nullable=False),
        sa.Column('display_name',sa.String(300),nullable=False),
        sa.Column('active',sa.Boolean(),nullable=False,server_default=sa.true()),
        sa.Column('last_sync_at',sa.DateTime(timezone=True)),
        sa.Column('last_sync_status',sa.String(20),nullable=False,server_default='NEVER_RUN'),
        sa.Column('last_error',sa.String(500)),
        sa.Column('last_item_count',sa.Integer(),nullable=False,server_default='0'),
        sa.Column('consecutive_failures',sa.Integer(),nullable=False,server_default='0'),
        sa.Column('created_at',sa.DateTime(timezone=True),nullable=False,server_default=sa.func.now()),
        sa.UniqueConstraint('connector_kind','locator',name='uq_source_registration_locator'))
    op.create_table('source_items',
        sa.Column('id',pg.UUID(as_uuid=True),primary_key=True),
        sa.Column('registration_id',pg.UUID(as_uuid=True),sa.ForeignKey('source_registrations.id',ondelete='CASCADE'),nullable=False),
        sa.Column('external_id',sa.String(2000),nullable=False),
        sa.Column('title',sa.String(1000),nullable=False),
        sa.Column('content',sa.Text(),nullable=False),
        sa.Column('content_sha256',sa.String(64),nullable=False),
        sa.Column('mime_type',sa.String(120),nullable=False),
        sa.Column('missing_upstream',sa.Boolean(),nullable=False,server_default=sa.false()),
        sa.Column('updated_at',sa.DateTime(timezone=True),nullable=False,server_default=sa.func.now()),
        sa.UniqueConstraint('registration_id','external_id',name='uq_source_item_external'))

def downgrade():
    op.drop_table('source_items')
    op.drop_table('source_registrations')
