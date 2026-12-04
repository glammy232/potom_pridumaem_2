"""Initial MVP storage. JSON documents version application snapshots; FK wallets and ledger are relational."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
revision='0001'
down_revision=None
branch_labels=None
depends_on=None

def upgrade():
    op.create_table('transaction_mutex',sa.Column('id',sa.Integer(),primary_key=True))
    op.bulk_insert(sa.table('transaction_mutex',sa.column('id',sa.Integer())),[{'id':1}])
    op.create_table('users',sa.Column('id',sa.String(),primary_key=True),sa.Column('login',sa.String(32),nullable=False,unique=True),sa.Column('password_hash',sa.String(),nullable=False))
    op.create_table('auth_sessions',sa.Column('token_hash',sa.String(64),primary_key=True),sa.Column('user_id',sa.String(),sa.ForeignKey('users.id'),nullable=False),sa.Column('expires_at',sa.BigInteger(),nullable=False))
    op.create_index('ix_auth_sessions_user_id','auth_sessions',['user_id'])
    op.create_table('wallets',sa.Column('user_id',sa.String(),sa.ForeignKey('users.id'),primary_key=True),sa.Column('available_minor',sa.BigInteger(),nullable=False),sa.CheckConstraint('available_minor >= 0',name='wallet_nonnegative'))
    op.create_table('documents',sa.Column('id',sa.String(),primary_key=True),sa.Column('kind',sa.String(),nullable=False),sa.Column('data',sa.JSON().with_variant(JSONB(), 'postgresql'),nullable=False))
    op.create_index('ix_documents_kind','documents',['kind'])
    op.create_table('ledger',sa.Column('id',sa.String(),primary_key=True),sa.Column('user_id',sa.String(),sa.ForeignKey('users.id'),nullable=False),sa.Column('deal_id',sa.String(),nullable=True),sa.Column('event_id',sa.String(),nullable=False),sa.Column('type',sa.String(),nullable=False),sa.Column('amount_minor',sa.BigInteger(),nullable=False),sa.Column('available_delta',sa.BigInteger(),nullable=False),sa.Column('reserved_delta',sa.BigInteger(),nullable=False),sa.Column('virtual_time',sa.String(),nullable=False),sa.Column('detail',sa.JSON().with_variant(JSONB(), 'postgresql'),nullable=False),sa.CheckConstraint('amount_minor > 0',name='ledger_amount_positive'))
    op.create_index('ix_ledger_user_id','ledger',['user_id'])
    op.create_index('ix_ledger_deal_id','ledger',['deal_id'])

def downgrade():
    for table in ('ledger','documents','wallets','auth_sessions','users','transaction_mutex'):
        op.drop_table(table)
