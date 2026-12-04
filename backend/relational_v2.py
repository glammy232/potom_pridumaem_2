"""Revision 0002 relational projection. Keep DDL stable for historical migrations."""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


def define_tables(metadata):
    json_type = sa.JSON().with_variant(JSONB(), 'postgresql')
    def table(name, *columns):
        return sa.Table(name, metadata, *columns)
    def col(name, kind=sa.String(), **kw):
        return sa.Column(name, kind, nullable=False, **kw)
    deals = table('deals', col('id', primary_key=True), sa.Column('creator_id', sa.String(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('recipient_id', sa.String(), sa.ForeignKey('users.id')), col('version', sa.Integer()), col('status'),
        col('updated_at', sa.DateTime(timezone=True)), sa.Column('sent_at', sa.DateTime(timezone=True)),
        sa.CheckConstraint('version > 0', name='deal_version_positive'))
    sa.Index('ix_deals_outgoing', deals.c.creator_id, deals.c.status, deals.c.id)
    sa.Index('ix_deals_incoming', deals.c.recipient_id, deals.c.sent_at, deals.c.id)
    versions = table('contract_versions', sa.Column('deal_id', sa.String(), sa.ForeignKey('deals.id'), primary_key=True),
        col('version', sa.Integer(), primary_key=True), col('data', json_type), sa.Column('dsl_sha256', sa.String(64)),
        col('sealed', sa.Boolean()), sa.CheckConstraint('version > 0', name='contract_version_positive'),
        sa.UniqueConstraint('deal_id','version','dsl_sha256', name='uq_version_hash'))
    messages = table('deal_messages', col('deal_id', primary_key=True), col('version', sa.Integer(), primary_key=True),
        col('position', sa.Integer(), primary_key=True), col('data', json_type),
        sa.ForeignKeyConstraint(['deal_id','version'], ['contract_versions.deal_id','contract_versions.version']))
    reports = table('verification_reports', col('deal_id', primary_key=True), col('version', sa.Integer(), primary_key=True),
        col('data', json_type), sa.ForeignKeyConstraint(['deal_id','version'], ['contract_versions.deal_id','contract_versions.version']))
    signatures = table('signatures', col('deal_id', primary_key=True), col('version', sa.Integer(), primary_key=True),
        sa.Column('party_id', sa.String(), sa.ForeignKey('users.id'), primary_key=True), col('dsl_sha256', sa.String(64)),
        col('approved_at', sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(['deal_id','version','dsl_sha256'], ['contract_versions.deal_id','contract_versions.version','contract_versions.dsl_sha256']))
    runs = table('executions', col('id', primary_key=True), col('deal_id', unique=True), col('version', sa.Integer()),
        col('revision', sa.Integer()), col('state', json_type),
        sa.ForeignKeyConstraint(['deal_id','version'], ['contract_versions.deal_id','contract_versions.version']),
        sa.CheckConstraint('revision >= 0', name='execution_revision_nonnegative'))
    reserves = table('reserves', sa.Column('execution_id', sa.String(), sa.ForeignKey('executions.id'), primary_key=True),
        col('reserve_id', primary_key=True), sa.Column('user_id', sa.String(), sa.ForeignKey('wallets.user_id'), nullable=False),
        col('kind'), col('amount_minor', sa.BigInteger()),
        sa.CheckConstraint('amount_minor >= 0 AND amount_minor <= 9223372036854775807', name='reserve_amount_range'),
        sa.CheckConstraint("kind IN ('payment', 'deposit')", name='reserve_kind'))
    sa.Index('ix_reserves_user_id', reserves.c.user_id)
    events = table('execution_events', sa.Column('execution_id', sa.String(), sa.ForeignKey('executions.id'), primary_key=True),
        col('event_id', primary_key=True), col('body_hash', sa.String(64)), col('response', json_type))
    idem = table('idempotency_commands', col('key', primary_key=True), col('fingerprint', sa.String(64)), col('response', json_type))
    return {t.name:t for t in (deals, versions, messages, reports, signatures, runs, reserves, events, idem)}


def project(db, tables, key, kind, data):
    """Write projections inside the caller's transaction; documents retain DTO shape."""
    from datetime import datetime
    def stamp(value):
        return datetime.fromisoformat(value.replace('Z', '+00:00')) if value else None
    def upsert(name, identity, values):
        t = tables[name]
        where = sa.and_(*(t.c[k] == v for k,v in identity.items()))
        old = db.execute(sa.select(t).where(where)).mappings().first()
        if old is None:
            db.execute(t.insert().values(**identity, **values))
        elif any(old[k] != v for k,v in values.items()):
            db.execute(t.update().where(where).values(**values))
        return old
    if kind in ('deal', 'version'):
        d = data
        if kind == 'deal':
            upsert('deals', {'id':d['deal_id']}, dict(creator_id=d['creator_id'], recipient_id=d.get('recipient_id'),
                version=d['version'], status=d['status'], updated_at=stamp(d['updated_at']), sent_at=stamp(d.get('sent_at'))))
        identity = dict(deal_id=d['deal_id'], version=d['version'])
        t = tables['contract_versions']
        where = sa.and_(t.c.deal_id == d['deal_id'], t.c.version == d['version'])
        old = db.execute(sa.select(t).where(where)).mappings().first()
        contract = d.get('contract')
        from shared.models import canonical_hash
        digest = canonical_hash(contract) if contract else None
        if old and old['sealed'] and (old['dsl_sha256'] != digest or old['data'] != (contract or {})):
            raise ValueError('Sealed contract version is immutable')
        sealed = bool(d.get('approvals') or d.get('simulation_id') or kind == 'version')
        upsert('contract_versions', identity, dict(data=contract or {}, dsl_sha256=digest, sealed=sealed or bool(old and old['sealed'])))
        for name in ('deal_messages', 'verification_reports'):
            child=tables[name]
            db.execute(child.delete().where(sa.and_(child.c.deal_id==d['deal_id'], child.c.version==d['version'])))
        for i,message in enumerate(d.get('messages', [])):
            db.execute(tables['deal_messages'].insert().values(**identity, position=i, data=message))
        if d.get('verification'):
            db.execute(tables['verification_reports'].insert().values(**identity, data=d['verification']))
        for approval in d.get('approvals', []):
            if approval['version'] != d['version'] or approval['dsl_sha256'] != digest:
                raise ValueError('Signature does not match contract version')
            upsert('signatures', dict(**identity, party_id=approval['party_id']),
                dict(dsl_sha256=approval['dsl_sha256'], approved_at=stamp(approval['approved_at'])))
    elif kind == 'run':
        c=data['contract']
        upsert('executions', {'id':data['simulation_id']}, dict(deal_id=data['deal_id'], version=c['version'], revision=data['revision'], state=data['state']))
        t=tables['reserves']
        db.execute(t.delete().where(t.c.execution_id==data['simulation_id']))
        payer=next(p['party_id'] for p in c['parties'] if p['role']=='payer')
        for reserve_id, amount in data['state']['reserves'].items():
            db.execute(t.insert().values(execution_id=data['simulation_id'], reserve_id=reserve_id, user_id=payer,
                kind=reserve_id if reserve_id in ('deposit', 'advance') else 'payment', amount_minor=amount))
    elif kind == 'event':
        # UUID execution IDs contain no colon; command IDs may contain colons.
        _, execution_id, event_id = key.split(':', 2)
        upsert('execution_events', dict(execution_id=execution_id, event_id=event_id), data)
    elif kind == 'idempotency':
        upsert('idempotency_commands', {'key':key}, data)
