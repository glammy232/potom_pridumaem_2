"""Add listings, human conversations and private assistant sessions."""
from alembic import op
import sqlalchemy as sa

from backend.marketplace_storage import define_marketplace_tables

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    metadata = sa.MetaData()
    # These are referenced by the new tables and must be present in metadata
    # while SQLAlchemy resolves each table's foreign keys.
    for name in ("users", "deals"):
        sa.Table(name, metadata, autoload_with=bind)
    tables = define_marketplace_tables(metadata)
    for table in tables.values():
        table.create(bind=bind, checkfirst=True)
    if bind.dialect.name == "postgresql":
        op.execute("""CREATE FUNCTION enforce_conversation_member_pair() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE low_id text; high_id text;
        BEGIN
          SELECT low_user_id, high_user_id INTO low_id, high_id FROM conversations WHERE id = NEW.conversation_id;
          IF low_id IS NULL OR (NEW.user_id IS DISTINCT FROM low_id AND NEW.user_id IS DISTINCT FROM high_id) THEN
            RAISE EXCEPTION 'conversation member must be one of the two participants' USING ERRCODE = '23514';
          END IF;
          RETURN NEW;
        END $$""")
        op.execute("CREATE TRIGGER conversation_member_pair BEFORE INSERT OR UPDATE OF conversation_id, user_id ON conversation_members FOR EACH ROW EXECUTE FUNCTION enforce_conversation_member_pair()")
        op.execute("""CREATE FUNCTION enforce_conversation_read_cursor() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE current_seq bigint;
        BEGIN
          SELECT last_seq INTO current_seq FROM conversations WHERE id = NEW.conversation_id;
          IF NEW.last_read_seq < OLD.last_read_seq OR NEW.last_read_seq > current_seq THEN
            RAISE EXCEPTION 'conversation read cursor must be monotonic and not exceed last seq' USING ERRCODE = '23514';
          END IF;
          RETURN NEW;
        END $$""")
        op.execute("CREATE TRIGGER conversation_read_cursor BEFORE UPDATE OF last_read_seq ON conversation_members FOR EACH ROW EXECUTE FUNCTION enforce_conversation_read_cursor()")
        op.execute("""CREATE FUNCTION enforce_conversation_message_seq() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE current_seq bigint;
        BEGIN
          SELECT last_seq INTO current_seq FROM conversations WHERE id = NEW.conversation_id;
          IF NEW.seq != current_seq + 1 THEN
            RAISE EXCEPTION 'conversation message seq must be the next sequence' USING ERRCODE = '23514';
          END IF;
          RETURN NEW;
        END $$""")
        op.execute("CREATE TRIGGER conversation_message_seq BEFORE INSERT ON conversation_messages FOR EACH ROW EXECUTE FUNCTION enforce_conversation_message_seq()")
        op.execute("""CREATE FUNCTION enforce_conversation_last_seq() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF NEW.last_seq < OLD.last_seq THEN RAISE EXCEPTION 'conversation sequence cannot decrease' USING ERRCODE = '23514'; END IF;
          RETURN NEW;
        END $$""")
        op.execute("CREATE TRIGGER conversation_last_seq BEFORE UPDATE OF last_seq ON conversations FOR EACH ROW EXECUTE FUNCTION enforce_conversation_last_seq()")
    else:
        op.execute("""CREATE TRIGGER conversation_member_pair BEFORE INSERT ON conversation_members
        WHEN NOT EXISTS (SELECT 1 FROM conversations c WHERE c.id=NEW.conversation_id AND NEW.user_id IN (c.low_user_id,c.high_user_id))
        BEGIN SELECT RAISE(ABORT, 'conversation member must be one of the two participants'); END""")
        op.execute("""CREATE TRIGGER conversation_member_pair_update BEFORE UPDATE OF conversation_id,user_id ON conversation_members
        WHEN NOT EXISTS (SELECT 1 FROM conversations c WHERE c.id=NEW.conversation_id AND NEW.user_id IN (c.low_user_id,c.high_user_id))
        BEGIN SELECT RAISE(ABORT, 'conversation member must be one of the two participants'); END""")
        op.execute("""CREATE TRIGGER conversation_read_cursor BEFORE UPDATE OF last_read_seq ON conversation_members
        WHEN NEW.last_read_seq < OLD.last_read_seq OR NEW.last_read_seq > (SELECT last_seq FROM conversations WHERE id=NEW.conversation_id)
        BEGIN SELECT RAISE(ABORT, 'conversation read cursor must be monotonic and not exceed last seq'); END""")
        op.execute("""CREATE TRIGGER conversation_message_seq BEFORE INSERT ON conversation_messages
        WHEN NEW.seq != (SELECT last_seq+1 FROM conversations WHERE id=NEW.conversation_id)
        BEGIN SELECT RAISE(ABORT, 'conversation message seq must be the next sequence'); END""")
        op.execute("""CREATE TRIGGER conversation_last_seq BEFORE UPDATE OF last_seq ON conversations
        WHEN NEW.last_seq < OLD.last_seq
        BEGIN SELECT RAISE(ABORT, 'conversation sequence cannot decrease'); END""")


def downgrade():
    bind = op.get_bind()
    metadata = sa.MetaData()
    # Refuse to discard user data. Empty schema upgrades remain reversible.
    names = (
        "outbox_events",
        "chat_extractions",
        "assistant_messages",
        "assistant_sessions",
        "conversation_deals",
        "conversation_messages",
        "conversation_members",
        "conversations",
        "listing_images",
        "listings",
    )
    for name in names:
        table = sa.Table(name, metadata, autoload_with=bind)
        if bind.execute(sa.select(sa.literal(1)).select_from(table).limit(1)).first() is not None:
            raise RuntimeError(f"Cannot downgrade 0005 while {name} contains data")
    if bind.dialect.name == "postgresql":
        for trigger, function, table in (
            ("conversation_member_pair", "enforce_conversation_member_pair", "conversation_members"),
            ("conversation_read_cursor", "enforce_conversation_read_cursor", "conversation_members"),
            ("conversation_message_seq", "enforce_conversation_message_seq", "conversation_messages"),
            ("conversation_last_seq", "enforce_conversation_last_seq", "conversations"),
        ):
            op.execute(f"DROP TRIGGER {trigger} ON {table}")
            op.execute(f"DROP FUNCTION {function}()")
    else:
        for trigger in (
            "conversation_member_pair", "conversation_member_pair_update",
            "conversation_read_cursor", "conversation_message_seq", "conversation_last_seq",
        ):
            op.execute(f"DROP TRIGGER {trigger}")
    for name in names:
        op.drop_table(name)
