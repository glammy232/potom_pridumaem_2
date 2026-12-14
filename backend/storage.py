"""Transactional persistence for the runnable MVP; PostgreSQL or SQLite development mode.

A single database mutex serializes writes across workers (MVP tradeoff). AI is called
outside this transaction. Relational constraints complement the service under this mutex.
"""
from contextlib import contextmanager
from copy import deepcopy
from uuid import uuid4
from datetime import datetime, timezone
from sqlalchemy import create_engine, String, BigInteger, JSON, ForeignKey, select, CheckConstraint, Index, event, DateTime, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, Session
from sqlalchemy.pool import StaticPool

class Base(DeclarativeBase):
    pass

class Mutex(Base):
    __tablename__ = 'transaction_mutex'
    id: Mapped[int] = mapped_column(primary_key=True)

class User(Base):
    __tablename__ = 'users'
    __table_args__ = (CheckConstraint('login = lower(trim(login)) AND length(login) >= 3 AND length(login) <= 32', name='login_normalized'),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    login: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String, nullable=False)

class AuthSession(Base):
    __tablename__ = 'auth_sessions'
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey('users.id'), index=True)
    expires_at: Mapped[int] = mapped_column(BigInteger)

class Wallet(Base):
    __tablename__ = 'wallets'
    __table_args__ = (CheckConstraint('available_minor >= 0', name='wallet_nonnegative'), CheckConstraint('available_minor <= 9223372036854775807', name='wallet_bigint_range'),)
    user_id: Mapped[str] = mapped_column(ForeignKey('users.id'), primary_key=True)
    available_minor: Mapped[int] = mapped_column(BigInteger, default=0)

class Record(Base):
    __tablename__ = 'documents'
    id: Mapped[str] = mapped_column(String, primary_key=True)
    kind: Mapped[str] = mapped_column(String, index=True)
    data: Mapped[dict] = mapped_column(JSON().with_variant(JSONB(), 'postgresql'), nullable=False)

class Ledger(Base):
    __tablename__ = 'ledger'
    __table_args__ = (CheckConstraint('amount_minor > 0', name='ledger_amount_positive'), Index('ix_ledger_user_history', 'user_id', 'id'), Index('ix_ledger_user_chronology','user_id','virtual_time','created_at','id'),)
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey('users.id'), index=True)
    deal_id: Mapped[str | None] = mapped_column(ForeignKey('deals.id'), index=True)
    event_id: Mapped[str] = mapped_column(String)
    type: Mapped[str] = mapped_column(String)
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    available_delta: Mapped[int] = mapped_column(BigInteger)
    reserved_delta: Mapped[int] = mapped_column(BigInteger)
    virtual_time: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),nullable=False,default=lambda:datetime.now(timezone.utc),server_default=func.now())
    detail: Mapped[dict] = mapped_column(JSON().with_variant(JSONB(), 'postgresql'))

from .relational_v2 import define_tables, project
RELATIONAL = define_tables(Base.metadata)
from .marketplace_storage import bind_metadata
MARKETPLACE = bind_metadata(Base.metadata)
from .draft_refresh_storage import define_refresh_tables
DRAFT_REFRESH = define_refresh_tables(Base.metadata)
_reserve_table = RELATIONAL['reserves']
for _constraint in list(_reserve_table.constraints):
    if _constraint.name == 'reserve_kind':
        _reserve_table.constraints.remove(_constraint)
_reserve_table.append_constraint(CheckConstraint("kind IN ('payment', 'deposit', 'advance')", name='reserve_kind'))

class Store:
    def __init__(self, url: str):
        options = dict(connect_args={'check_same_thread': False, 'timeout': 30}) if url.startswith('sqlite') else dict(pool_pre_ping=True)
        if url in ('sqlite://', 'sqlite:///:memory:'):
            options['poolclass'] = StaticPool
        self.engine = create_engine(url, **options)
        if self.engine.dialect.name == 'sqlite':
            @event.listens_for(self.engine, 'connect')
            def enable_foreign_keys(connection, _):
                connection.execute('PRAGMA foreign_keys=ON')

    def initialize(self):
        from alembic.migration import MigrationContext
        with self.engine.connect() as connection:
            if MigrationContext.configure(connection).get_current_revision() != '0006':
                raise RuntimeError('Database schema is not current; run python -m alembic upgrade head')
            if connection.execute(select(Mutex.id).where(Mutex.id == 1)).scalar_one_or_none() != 1:
                raise RuntimeError('Database mutex is missing')

    @contextmanager
    def transaction(self):
        with Session(self.engine, expire_on_commit=False) as db:
            try:
                if self.engine.dialect.name == 'sqlite':
                    db.connection().exec_driver_sql('BEGIN IMMEDIATE')
                else:
                    db.execute(select(Mutex).where(Mutex.id == 1).with_for_update()).scalar_one()
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    @staticmethod
    def get(db: Session, key: str):
        row = db.get(Record, key)
        return deepcopy(row.data) if row else None

    @staticmethod
    def put(db: Session, key: str, kind: str, data: dict):
        row = db.get(Record, key)
        if row is None:
            db.add(Record(id=key, kind=kind, data=data))
        else:
            row.data = data
        db.flush()
        project(db, RELATIONAL, key, kind, data)

    @staticmethod
    def all(db: Session, kind: str):
        return [deepcopy(r.data) for r in db.scalars(select(Record).where(Record.kind == kind))]
