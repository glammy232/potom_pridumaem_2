"""Add relational integrity projections, preserving and backfilling MVP documents."""
from alembic import op
import sqlalchemy as sa
from backend.relational_v2 import define_tables, project
revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade():
    bind=op.get_bind()
    metadata=sa.MetaData()
    for name in ('users', 'wallets'):
        sa.Table(name, metadata, autoload_with=bind)
    tables=define_tables(metadata)
    for t in tables.values():
        t.create(bind)
    documents=sa.Table('documents', sa.MetaData(), autoload_with=bind)
    rows=list(bind.execute(sa.select(documents)).mappings())
    for kind in ('deal','version','run','event','idempotency'):
        for row in rows:
            if row['kind']==kind:
                project(bind,tables,row['id'],kind,row['data'])

    with op.batch_alter_table('users') as batch:
        batch.create_check_constraint('login_normalized', 'login = lower(trim(login)) AND length(login) >= 3 AND length(login) <= 32')
    with op.batch_alter_table('wallets') as batch:
        batch.create_check_constraint('wallet_bigint_range', 'available_minor <= 9223372036854775807')
    with op.batch_alter_table('ledger') as batch:
        batch.create_foreign_key('fk_ledger_deal_id', 'deals', ['deal_id'], ['id'])
    op.create_index('ix_ledger_user_history', 'ledger', ['user_id','id'])
    if bind.dialect.name == 'postgresql':
        op.execute("""CREATE FUNCTION protect_sealed_version() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF OLD.sealed AND (TG_OP = 'DELETE' OR NEW.data IS DISTINCT FROM OLD.data
             OR NEW.dsl_sha256 IS DISTINCT FROM OLD.dsl_sha256 OR NOT NEW.sealed
             OR NEW.version != OLD.version OR NEW.deal_id != OLD.deal_id) THEN
            RAISE EXCEPTION 'Sealed contract version is immutable';
          END IF;
          IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
          RETURN NEW;
        END $$""")
        op.execute("CREATE TRIGGER sealed_version BEFORE UPDATE OR DELETE ON contract_versions FOR EACH ROW EXECUTE FUNCTION protect_sealed_version()")
    else:
        op.execute("""CREATE TRIGGER sealed_version_update BEFORE UPDATE ON contract_versions
        WHEN OLD.sealed AND (NEW.data != OLD.data OR NEW.dsl_sha256 IS NOT OLD.dsl_sha256 OR NOT NEW.sealed OR NEW.version != OLD.version OR NEW.deal_id != OLD.deal_id)
        BEGIN SELECT RAISE(ABORT, 'Sealed contract version is immutable'); END""")
        op.execute("""CREATE TRIGGER sealed_version_delete BEFORE DELETE ON contract_versions
        WHEN OLD.sealed BEGIN SELECT RAISE(ABORT, 'Sealed contract version is immutable'); END""")

    if bind.dialect.name == 'sqlite':
        violations = bind.exec_driver_sql('PRAGMA foreign_key_check').fetchall()
        if violations:
            raise ValueError('Legacy data violates foreign keys; restore backup and repair before retrying')


def downgrade():
    op.drop_index('ix_ledger_user_history', table_name='ledger')
    if op.get_bind().dialect.name == 'postgresql':
        op.execute('DROP TRIGGER sealed_version ON contract_versions')
        op.execute('DROP FUNCTION protect_sealed_version()')
    with op.batch_alter_table('ledger') as batch:
        batch.drop_constraint('fk_ledger_deal_id', type_='foreignkey')
    with op.batch_alter_table('wallets') as batch:
        batch.drop_constraint('wallet_bigint_range', type_='check')
    with op.batch_alter_table('users') as batch:
        batch.drop_constraint('login_normalized', type_='check')
    for name in ('idempotency_commands','execution_events','reserves','executions','signatures','verification_reports','deal_messages','contract_versions','deals'):
        op.drop_table(name)
