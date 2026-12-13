"""Refresh snapshots are independent of assistant_sessions' legacy source cursor."""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

def define_refresh_tables(metadata):
    j = sa.JSON().with_variant(JSONB(), 'postgresql')
    context = sa.Table('draft_context_states', metadata,
        sa.Column('deal_id', sa.String(), sa.ForeignKey('deals.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('owner_id', sa.String(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('conversation_id', sa.String(), sa.ForeignKey('conversations.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('baseline', j, nullable=False),
        sa.Column('analyzed', j, nullable=True),
        sa.Column('applied', j, nullable=True),
        sa.Column('dismissed', j, nullable=True),
    )
    preview = sa.Table('draft_refresh_previews', metadata,
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('deal_id', sa.String(), sa.ForeignKey('draft_context_states.deal_id', ondelete='CASCADE'), nullable=False),
        sa.Column('idempotency_key', sa.String(128), nullable=False),
        sa.Column('request_hash', sa.String(64), nullable=False),
        sa.Column('base_revision', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('snapshot', j, nullable=False),
        sa.Column('result', j, nullable=True),
        sa.Column('changes', j, nullable=True),
        sa.Column('apply_result', j, nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('deal_id', 'idempotency_key', name='uq_draft_preview_idempotency'),
        sa.CheckConstraint("status IN ('pending','completed','failed','applied')", name='draft_preview_status'),
        sa.CheckConstraint('base_revision > 0', name='draft_preview_revision'),
    )
    sa.Index('ix_draft_refresh_deal', preview.c.deal_id, preview.c.created_at)
    return {'context': context, 'preview': preview}
