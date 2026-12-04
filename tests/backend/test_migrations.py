from alembic import command
from alembic.config import Config
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine
from backend.storage import Base
from conftest import ROOT


def test_migration_matches_models_and_can_be_reapplied(database_url,monkeypatch):
    monkeypatch.setenv('DATABASE_URL',database_url)
    config=Config(str(ROOT/'alembic.ini'))
    command.upgrade(config,'head')
    engine=create_engine(database_url)
    with engine.connect() as connection:
        differences=compare_metadata(MigrationContext.configure(connection),Base.metadata)
    assert differences==[],differences
    command.downgrade(config,'base')
    command.upgrade(config,'head')
    engine.dispose()


def test_legacy_orphan_ledger_is_not_silently_migrated(database_url, monkeypatch):
    import pytest
    import sqlalchemy as sa
    monkeypatch.setenv('DATABASE_URL',database_url)
    config=Config(str(ROOT/'alembic.ini'))
    command.downgrade(config,'0001')
    engine=create_engine(database_url)
    try:
        metadata=sa.MetaData()
        users=sa.Table('users',metadata,autoload_with=engine)
        ledger=sa.Table('ledger',metadata,autoload_with=engine)
        with engine.begin() as db:
            db.execute(users.insert().values(id='user',login='user',password_hash='fixture'))
            db.execute(ledger.insert().values(id='orphan',user_id='user',deal_id='missing',event_id='legacy',type='freeze',amount_minor=1,available_delta=-1,reserved_delta=1,virtual_time='2026-12-01T00:00:00Z',detail={}))
        with pytest.raises((ValueError,sa.exc.IntegrityError)):
            command.upgrade(config,'head')
    finally:
        engine.dispose()


def test_0004_backfills_existing_ledger_without_changing_money(database_url, monkeypatch):
    import sqlalchemy as sa
    monkeypatch.setenv('DATABASE_URL', database_url)
    config = Config(str(ROOT/'alembic.ini'))
    command.downgrade(config, '0003')
    engine = create_engine(database_url)
    try:
        metadata = sa.MetaData()
        users = sa.Table('users', metadata, autoload_with=engine)
        ledger = sa.Table('ledger', metadata, autoload_with=engine)
        with engine.begin() as db:
            db.execute(users.insert().values(id='payer', login='payer', password_hash='test'))
            db.execute(ledger.insert().values(id='old', user_id='payer', event_id='old',
                type='top_up', amount_minor=123, available_delta=123, reserved_delta=0,
                virtual_time='2026-12-01T00:00:00Z', detail={'source':'legacy'}))
        command.upgrade(config, 'head')
        current = sa.Table('ledger', sa.MetaData(), autoload_with=engine)
        with engine.connect() as db:
            row = db.execute(sa.select(current)).mappings().one()
            assert row['created_at'] is not None
            assert row['amount_minor'] == row['available_delta'] == 123
            assert row['reserved_delta'] == 0 and row['detail'] == {'source':'legacy'}
            assert 'ix_ledger_user_chronology' in {i['name'] for i in sa.inspect(db).get_indexes('ledger')}
    finally:
        engine.dispose()


def test_0003_downgrade_refuses_existing_advance_reserve(database_url, monkeypatch):
    from datetime import datetime, timezone
    import pytest
    import sqlalchemy as sa
    from backend.storage import Store, RELATIONAL, User, Wallet
    monkeypatch.setenv('DATABASE_URL', database_url)
    config = Config(str(ROOT/'alembic.ini'))
    store = Store(database_url)
    t = RELATIONAL
    try:
        with store.transaction() as db:
            db.add(User(id='payer',login='payer',password_hash='test'))
            db.flush()
            db.add(Wallet(user_id='payer',available_minor=0))
            db.flush()
            db.execute(t['deals'].insert().values(id='deal',creator_id='payer',version=1,status='active',updated_at=datetime.now(timezone.utc)))
            db.execute(t['contract_versions'].insert().values(deal_id='deal',version=1,data={},sealed=False))
            db.execute(t['executions'].insert().values(id='run',deal_id='deal',version=1,revision=0,state={}))
            db.execute(t['reserves'].insert().values(execution_id='run',reserve_id='advance',user_id='payer',kind='advance',amount_minor=500))
        command.downgrade(config, '0003')
        with pytest.raises(ValueError,match='Return rental advances'):
            command.downgrade(config, '0002')
        with store.engine.connect() as db:
            assert db.execute(sa.text("SELECT amount_minor FROM reserves WHERE kind='advance'")).scalar_one() == 500
        command.upgrade(config, 'head')
    finally:
        store.engine.dispose()
