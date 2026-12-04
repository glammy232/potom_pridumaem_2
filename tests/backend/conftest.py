import json
from pathlib import Path
import pytest
from shared.models import build_snapshot, Party, ExecutionContext

ROOT = Path(__file__).resolve().parents[2]

@pytest.fixture
def make_contract():
    def make(template='sale', **term_changes):
        value = json.loads((ROOT / 'shared/examples/v0.2' / f'{template}.json').read_text())
        value['terms'].update(term_changes)
        initial = value['terms'].get('starts_at', '2026-12-01T00:00:00Z')
        return build_snapshot(template=template, terms=value['terms'], contract_id='contract-1', session_id='session-1', version=1,
            parties=[Party(party_id='payer', wallet_id='wallet:payer', login='buyer', role='payer'), Party(party_id='payee', wallet_id='wallet:payee', login='seller', role='payee')],
            context=ExecutionContext(initial_time=initial))
    return make

@pytest.fixture
def database_url(tmp_path):
    import os
    from uuid import uuid4
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url
    url=os.getenv('TEST_DATABASE_URL')
    if not url:
        local = 'sqlite:///' + str(tmp_path/'test.sqlite3')
        migrate(local)
        yield local
        return
    namespace='test_' + uuid4().hex
    admin=create_engine(url)
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{namespace}"'))
    scoped=make_url(url).update_query_dict({'options':f'-csearch_path={namespace}'})
    try:
        scoped_url = scoped.render_as_string(hide_password=False)
        migrate(scoped_url)
        yield scoped_url
    finally:
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{namespace}" CASCADE'))
        admin.dispose()


def migrate(url):
    from alembic import command
    from alembic.config import Config
    config=Config(str(ROOT/'alembic.ini'))
    config.set_main_option('sqlalchemy.url',url.replace('%','%%'))
    # env.py uses this supplied URL rather than the application environment.
    config.attributes['database_url']=url
    command.upgrade(config,'head')
