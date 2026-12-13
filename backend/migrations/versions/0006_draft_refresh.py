"""Independent analyzed/applied/dismissed snapshots and immutable AI previews."""
from alembic import op
import sqlalchemy as sa
from backend.draft_refresh_storage import define_refresh_tables
revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None

def upgrade():
    bind = op.get_bind(); metadata = sa.MetaData()
    links = sa.Table("conversation_deals", metadata, autoload_with=bind)
    duplicates = sa.select(links.c.deal_id).group_by(links.c.deal_id).having(sa.func.count() > 1).limit(1)
    if bind.execute(duplicates).first():
        raise RuntimeError("Resolve multiple conversations per deal before upgrading to 0006")
    op.create_index("uq_conversation_deals_deal", "conversation_deals", ["deal_id"], unique=True)
    op.drop_index("ix_conversation_deals_deal", table_name="conversation_deals")
    for name in ('users', 'deals', 'conversations'):
        sa.Table(name, metadata, autoload_with=bind)
    for table in define_refresh_tables(metadata).values():
        table.create(bind)

def downgrade():
    bind = op.get_bind(); metadata = sa.MetaData()
    for name in ('draft_refresh_previews', 'draft_context_states'):
        table = sa.Table(name, metadata, autoload_with=bind)
        if bind.execute(sa.select(sa.literal(1)).select_from(table).limit(1)).first():
            raise RuntimeError('Cannot discard populated draft refresh history')
    op.drop_table('draft_refresh_previews'); op.drop_table('draft_context_states')
    op.create_index("ix_conversation_deals_deal", "conversation_deals", ["deal_id"])
    op.drop_index("uq_conversation_deals_deal", table_name="conversation_deals")
