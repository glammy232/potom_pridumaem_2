"""Stable chronological ledger pagination, including operations at one virtual instant."""
from alembic import op
import sqlalchemy as sa
revision='0004'
down_revision='0003'
branch_labels=None
depends_on=None

def upgrade():
    mode='always' if op.get_bind().dialect.name=='sqlite' else 'auto'
    with op.batch_alter_table('ledger',recreate=mode) as batch:
        batch.add_column(sa.Column('created_at',sa.DateTime(timezone=True),nullable=False,server_default=sa.func.now()))
    op.create_index('ix_ledger_user_chronology','ledger',['user_id','virtual_time','created_at','id'])

def downgrade():
    op.drop_index('ix_ledger_user_chronology',table_name='ledger')
    with op.batch_alter_table('ledger') as batch:batch.drop_column('created_at')
