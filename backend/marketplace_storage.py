"""Transactional storage for listings, human conversations and private AI sessions.

This module deliberately defines persistence only. HTTP DTOs, upload transports,
and AI orchestration belong to the owning application teams.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
from typing import Any
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session


def define_marketplace_tables(metadata: sa.MetaData, *, unique_deal: bool = False) -> dict[str, sa.Table]:
    """Define revision 0005 tables on the application's shared metadata."""
    json_type = sa.JSON().with_variant(JSONB(), "postgresql")
    def col(name: str, kind: sa.types.TypeEngine = sa.String(), *args: Any, **kw: Any) -> sa.Column:
        return sa.Column(name, kind, *args, nullable=False, **kw)

    listings = sa.Table(
        "listings", metadata,
        col("id", sa.String(), primary_key=True),
        col("author_id", sa.String(), sa.ForeignKey("users.id", ondelete="RESTRICT")),
        sa.Column("template", sa.String(32)),
        sa.Column("title", sa.String(200)),
        sa.Column("description", sa.Text()),
        sa.Column("pricing_mode", sa.String(32)),
        sa.Column("amount_minor", sa.BigInteger()),
        sa.Column("city_id", sa.String(128)),
        sa.Column("service_mode", sa.String(16)),
        col("status", sa.String(16), server_default="draft"),
        col("revision", sa.Integer(), server_default="1"),
        col("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        col("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("id", "author_id", name="uq_listings_id_author"),
        sa.CheckConstraint("template IS NULL OR template IN ('sale', 'rental', 'service')", name="listing_template"),
        sa.CheckConstraint("amount_minor IS NULL OR amount_minor >= 0", name="listing_amount_nonnegative"),
        sa.CheckConstraint("service_mode IS NULL OR service_mode IN ('local', 'remote', 'hybrid')", name="listing_service_mode"),
        sa.CheckConstraint("pricing_mode IS NULL OR pricing_mode IN ('fixed', 'from')", name="listing_pricing_mode"),
        sa.CheckConstraint("status IN ('draft', 'published', 'archived')", name="listing_status"),
        sa.CheckConstraint("revision > 0", name="listing_revision_positive"),
    )
    sa.Index("ix_listings_catalog", listings.c.status, listings.c.city_id, listings.c.template, listings.c.service_mode, listings.c.updated_at, listings.c.id)
    sa.Index("ix_listings_author_status", listings.c.author_id, listings.c.status, listings.c.updated_at, listings.c.id)

    listing_images = sa.Table(
        "listing_images", metadata,
        col("id", sa.String(), primary_key=True),
        col("owner_id", sa.String(), sa.ForeignKey("users.id", ondelete="RESTRICT")),
        sa.Column("listing_id", sa.String()),
        col("object_key", sa.String(512), unique=True),
        col("mime_type", sa.String(64)),
        col("byte_count", sa.BigInteger()),
        sa.Column("width", sa.Integer()),
        sa.Column("height", sa.Integer()),
        sa.Column("position", sa.Integer()),
        col("state", sa.String(16), server_default="pending"),
        col("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        col("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["listing_id", "owner_id"], ["listings.id", "listings.author_id"], ondelete="RESTRICT", name="fk_listing_images_listing_owner"),
        sa.CheckConstraint("mime_type IN ('image/jpeg', 'image/png', 'image/webp')", name="listing_image_mime"),
        sa.CheckConstraint("byte_count BETWEEN 1 AND 5242880", name="listing_image_size"),
        sa.CheckConstraint("(width IS NULL AND height IS NULL) OR (width > 0 AND height > 0)", name="listing_image_dimensions"),
        sa.CheckConstraint("position IS NULL OR position >= 0", name="listing_image_position"),
        sa.CheckConstraint("state IN ('pending', 'ready', 'deleted')", name="listing_image_state"),
        sa.CheckConstraint("state != 'ready' OR (width IS NOT NULL AND height IS NOT NULL)", name="listing_image_ready_dimensions"),
    )
    sa.Index("uq_listing_image_position", listing_images.c.listing_id, listing_images.c.position, unique=True)
    sa.Index("ix_listing_images_owner_state", listing_images.c.owner_id, listing_images.c.state, listing_images.c.created_at)

    conversations = sa.Table(
        "conversations", metadata,
        col("id", sa.String(), primary_key=True),
        sa.Column("listing_id", sa.String(), sa.ForeignKey("listings.id", ondelete="RESTRICT")),
        col("low_user_id", sa.String(), sa.ForeignKey("users.id", ondelete="RESTRICT")),
        col("high_user_id", sa.String(), sa.ForeignKey("users.id", ondelete="RESTRICT")),
        col("last_seq", sa.BigInteger(), server_default="0"),
        col("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        col("last_activity", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.CheckConstraint("low_user_id < high_user_id", name="conversation_pair_order"),
        sa.CheckConstraint("last_seq >= 0", name="conversation_last_seq_nonnegative"),
    )
    sa.Index("uq_conversation_listing_pair", conversations.c.listing_id, conversations.c.low_user_id, conversations.c.high_user_id, unique=True, postgresql_where=conversations.c.listing_id.is_not(None), sqlite_where=conversations.c.listing_id.is_not(None))
    sa.Index("uq_conversation_legacy_pair", conversations.c.low_user_id, conversations.c.high_user_id, unique=True, postgresql_where=conversations.c.listing_id.is_(None), sqlite_where=conversations.c.listing_id.is_(None))
    sa.Index("ix_conversations_activity", conversations.c.last_activity, conversations.c.id)

    conversation_members = sa.Table(
        "conversation_members", metadata,
        col("conversation_id", sa.String(), sa.ForeignKey("conversations.id", ondelete="CASCADE"), primary_key=True),
        col("user_id", sa.String(), sa.ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True),
        col("last_read_seq", sa.BigInteger(), server_default="0"),
        col("joined_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.CheckConstraint("last_read_seq >= 0", name="conversation_read_seq_nonnegative"),
    )
    sa.Index("ix_conversation_members_user", conversation_members.c.user_id, conversation_members.c.conversation_id)

    conversation_messages = sa.Table(
        "conversation_messages", metadata,
        col("id", sa.String(), primary_key=True),
        col("conversation_id", sa.String(), sa.ForeignKey("conversations.id", ondelete="CASCADE")),
        col("seq", sa.BigInteger()),
        sa.Column("sender_id", sa.String()),
        col("kind", sa.String(16)),
        sa.Column("text", sa.Text()),
        sa.Column("payload", json_type),
        sa.Column("client_message_id", sa.String(128)),
        sa.Column("fingerprint", sa.String(64)),
        col("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("conversation_id", "seq", name="uq_conversation_message_seq"),
        sa.UniqueConstraint("conversation_id", "sender_id", "client_message_id", name="uq_conversation_message_idempotency"),
        sa.ForeignKeyConstraint(["conversation_id", "sender_id"], ["conversation_members.conversation_id", "conversation_members.user_id"], ondelete="RESTRICT", name="fk_conversation_message_member"),
        sa.CheckConstraint("seq > 0", name="conversation_message_seq_positive"),
        sa.CheckConstraint("kind IN ('text', 'system')", name="conversation_message_kind"),
        sa.CheckConstraint("(kind = 'text' AND sender_id IS NOT NULL AND text IS NOT NULL AND length(trim(text)) > 0 AND client_message_id IS NOT NULL AND fingerprint IS NOT NULL) OR (kind = 'system' AND sender_id IS NULL AND payload IS NOT NULL AND client_message_id IS NULL AND fingerprint IS NULL)", name="conversation_message_shape"),
        sa.CheckConstraint("fingerprint IS NULL OR length(fingerprint) = 64", name="conversation_message_fingerprint_length"),
    )
    sa.Index("ix_conversation_messages_page", conversation_messages.c.conversation_id, conversation_messages.c.seq.desc())

    conversation_deals = sa.Table(
        "conversation_deals", metadata,
        col("conversation_id", sa.String(), sa.ForeignKey("conversations.id", ondelete="CASCADE"), primary_key=True),
        col("deal_id", sa.String(), sa.ForeignKey("deals.id", ondelete="RESTRICT"), primary_key=True),
        col("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    if unique_deal:
        sa.Index("uq_conversation_deals_deal", conversation_deals.c.deal_id, unique=True)
    else:  # Historical migration 0005.
        sa.Index("ix_conversation_deals_deal", conversation_deals.c.deal_id)

    assistant_sessions = sa.Table(
        "assistant_sessions", metadata,
        col("id", sa.String(), primary_key=True),
        col("owner_id", sa.String(), sa.ForeignKey("users.id", ondelete="RESTRICT")),
        col("conversation_id", sa.String(), sa.ForeignKey("conversations.id", ondelete="RESTRICT")),
        col("source_max_seq", sa.BigInteger()),
        col("source_hash", sa.String(64)),
        col("source_snapshot", json_type),
        col("status", sa.String(16), server_default="active"),
        col("draft", json_type, server_default=sa.text("'{}'")),
        col("revision", sa.Integer(), server_default="1"),
        sa.Column("active_question", json_type),
        col("is_stale", sa.Boolean(), server_default=sa.false()),
        col("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        col("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.CheckConstraint("source_max_seq >= 0", name="assistant_source_seq_nonnegative"),
        sa.CheckConstraint("length(source_hash) = 64", name="assistant_source_hash_length"),
        sa.CheckConstraint("status IN ('active', 'complete', 'abandoned')", name="assistant_session_status"),
        sa.CheckConstraint("revision > 0", name="assistant_session_revision_positive"),
    )
    sa.Index("uq_assistant_active_owner_conversation", assistant_sessions.c.owner_id, assistant_sessions.c.conversation_id, unique=True, postgresql_where=assistant_sessions.c.status == "active", sqlite_where=assistant_sessions.c.status == "active")
    sa.Index("ix_assistant_sessions_owner", assistant_sessions.c.owner_id, assistant_sessions.c.updated_at.desc())

    assistant_messages = sa.Table(
        "assistant_messages", metadata,
        col("id", sa.String(), primary_key=True),
        col("session_id", sa.String(), sa.ForeignKey("assistant_sessions.id", ondelete="CASCADE")),
        col("seq", sa.BigInteger()),
        col("role", sa.String(16)),
        sa.Column("text", sa.Text()),
        sa.Column("payload", json_type),
        col("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("session_id", "seq", name="uq_assistant_message_seq"),
        sa.CheckConstraint("seq > 0", name="assistant_message_seq_positive"),
        sa.CheckConstraint("role IN ('user', 'assistant', 'system')", name="assistant_message_role"),
    )
    sa.Index("ix_assistant_messages_page", assistant_messages.c.session_id, assistant_messages.c.seq)

    chat_extractions = sa.Table(
        "chat_extractions", metadata,
        col("id", sa.String(), primary_key=True),
        col("session_id", sa.String(), sa.ForeignKey("assistant_sessions.id", ondelete="CASCADE")),
        col("revision", sa.Integer()),
        col("source_max_seq", sa.BigInteger()),
        col("source_message_ids", json_type),
        col("field_sources", json_type),
        col("conflicts", json_type, server_default=sa.text("'[]'")),
        col("missing_fields", json_type, server_default=sa.text("'[]'")),
        col("model_version", sa.String(128)),
        col("prompt_version", sa.String(128)),
        col("schema_version", sa.String(128)),
        col("state", sa.String(16), server_default="pending"),
        sa.Column("result", json_type),
        col("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        col("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("session_id", "revision", name="uq_chat_extraction_revision"),
        sa.CheckConstraint("revision > 0", name="chat_extraction_revision_positive"),
        sa.CheckConstraint("source_max_seq >= 0", name="chat_extraction_source_seq_nonnegative"),
        sa.CheckConstraint("state IN ('pending', 'completed', 'failed', 'stale')", name="chat_extraction_state"),
    )
    sa.Index("ix_chat_extractions_session", chat_extractions.c.session_id, chat_extractions.c.revision.desc())

    outbox_events = sa.Table(
        "outbox_events", metadata,
        col("id", sa.String(), primary_key=True),
        col("aggregate_type", sa.String(64)),
        col("aggregate_id", sa.String(128)),
        col("event_type", sa.String(128)),
        col("payload", json_type),
        col("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        col("attempts", sa.Integer(), server_default="0"),
        sa.CheckConstraint("attempts >= 0", name="outbox_attempts_nonnegative"),
    )
    sa.Index("ix_outbox_pending", outbox_events.c.created_at, outbox_events.c.id, postgresql_where=outbox_events.c.published_at.is_(None), sqlite_where=outbox_events.c.published_at.is_(None))

    return {table.name: table for table in (
        listings, listing_images, conversations, conversation_members,
        conversation_messages, conversation_deals, assistant_sessions,
        assistant_messages, chat_extractions, outbox_events,
    )}


TABLES: dict[str, sa.Table] | None = None


def bind_metadata(metadata: sa.MetaData) -> dict[str, sa.Table]:
    """Register these tables on the app's Alembic metadata once."""
    global TABLES
    if TABLES is None:
        TABLES = define_marketplace_tables(metadata, unique_deal=True)
    return TABLES


@dataclass
class StorageError(Exception):
    code: str
    detail: str = ""

    def __str__(self) -> str:
        return f"{self.code}: {self.detail}" if self.detail else self.code


def message_fingerprint(kind: str, text: str, payload: dict[str, Any] | None) -> str:
    canonical = json.dumps({"kind": kind, "text": text, "payload": payload}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256(canonical.encode("utf-8")).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso_utc(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


class MarketplaceStorage:
    """Store commands. Pass the application's Store so writes share its mutex."""
    def __init__(self, store: Any):
        from .storage import Base, RELATIONAL
        self.store = store
        if TABLES is None:
            bind_metadata(Base.metadata)
        self.t = {**RELATIONAL, **TABLES}

    @staticmethod
    def _profile_name(db: Session, user_id: str) -> str:
        documents = sa.Table("documents", sa.MetaData(), autoload_with=db.get_bind())
        row = db.execute(sa.select(documents.c.data).where(documents.c.id == f"profile:{user_id}")).scalar_one_or_none()
        return (row or {}).get("full_name", "") if isinstance(row, dict) else ""

    @staticmethod
    def _actor_is_member(db: Session, members: sa.Table, conversation_id: str, actor_id: str) -> bool:
        return db.execute(sa.select(members.c.user_id).where(
            members.c.conversation_id == conversation_id,
            members.c.user_id == actor_id,
        )).scalar_one_or_none() is not None

    def create_listing(self, actor_id: str, values: dict[str, Any]) -> dict[str, Any]:
        t = self.t["listings"]
        listing_id = str(uuid4())
        now = _now()
        allowed = {"template", "title", "description", "pricing_mode", "amount_minor", "city_id", "service_mode"}
        if values.keys() - allowed:
            raise StorageError("INVALID_LISTING_FIELDS")
        row = {key: values[key] for key in allowed if key in values}
        row.update(id=listing_id, author_id=actor_id, status="draft", revision=1, created_at=now, updated_at=now)
        with self.store.transaction() as db:
            db.execute(t.insert().values(**row))
        return row

    def update_draft(self, actor_id: str, listing_id: str, expected_revision: int, changes: dict[str, Any]) -> dict[str, Any]:
        t = self.t["listings"]
        allowed = {"template", "title", "description", "pricing_mode", "amount_minor", "city_id", "service_mode"}
        if not changes or changes.keys() - allowed:
            raise StorageError("INVALID_LISTING_FIELDS")
        now = _now()
        with self.store.transaction() as db:
            current = db.execute(sa.select(t).where(t.c.id == listing_id).with_for_update()).mappings().one_or_none()
            if current is None or current["author_id"] != actor_id:
                raise StorageError("LISTING_NOT_FOUND")
            if current["status"] != "draft":
                raise StorageError("LISTING_NOT_EDITABLE")
            if current["revision"] != expected_revision:
                raise StorageError("REVISION_CONFLICT")
            db.execute(t.update().where(t.c.id == listing_id).values(**changes, revision=expected_revision + 1, updated_at=now))
            result = dict(current)
            result.update(changes, revision=expected_revision + 1, updated_at=now)
        return result

    def add_uploaded_image(self, actor_id: str, object_key: str, mime_type: str, byte_count: int,
                           width: int | None, height: int | None, listing_id: str | None = None,
                           position: int | None = None) -> dict[str, Any]:
        t = self.t["listing_images"]
        if (mime_type not in ("image/jpeg", "image/png", "image/webp") or
            not 1 <= byte_count <= 5 * 1024 * 1024 or
            (width is None) != (height is None) or
            (width is not None and (width <= 0 or height is None or height <= 0)) or
            (position is not None and position < 0) or not object_key):
            raise StorageError("INVALID_IMAGE")
        now = _now()
        row = dict(id=str(uuid4()), owner_id=actor_id, listing_id=listing_id, object_key=object_key,
                   mime_type=mime_type, byte_count=byte_count, width=width, height=height,
                   position=position, state="pending", created_at=now, updated_at=now)
        with self.store.transaction() as db:
            listing_row = None
            if listing_id is not None:
                listing = db.execute(sa.select(self.t["listings"].c.author_id, self.t["listings"].c.status).where(
                    self.t["listings"].c.id == listing_id
                ).with_for_update()).one_or_none()
                if listing is None or listing.author_id != actor_id:
                    raise StorageError("LISTING_NOT_FOUND")
                if listing.status != "draft":
                    raise StorageError("LISTING_NOT_EDITABLE")
                listing_row = listing
                collision = db.execute(sa.select(t.c.id).where(
                    t.c.listing_id == listing_id, t.c.position == position,
                    t.c.state != "deleted",
                ).limit(1)).scalar_one_or_none() if position is not None else None
                if collision is not None:
                    raise StorageError("IMAGE_POSITION_CONFLICT")
            db.execute(t.insert().values(**row))
            if listing_row is not None:
                db.execute(self.t["listings"].update().where(self.t["listings"].c.id == listing_id)
                    .values(revision=self.t["listings"].c.revision + 1, updated_at=now))
        return row

    def complete_image_upload(self, actor_id: str, image_id: str, mime_type: str, byte_count: int,
                              width: int, height: int) -> dict[str, Any]:
        """Mark an upload ready only after the caller decoded and validated its bytes."""
        t = self.t["listing_images"]
        now = _now()
        with self.store.transaction() as db:
            image = db.execute(sa.select(t).where(t.c.id == image_id).with_for_update()).mappings().one_or_none()
            if image is None or image["owner_id"] != actor_id:
                raise StorageError("IMAGE_NOT_FOUND")
            if image["state"] != "pending":
                raise StorageError("IMAGE_NOT_PENDING")
            values = dict(mime_type=mime_type, byte_count=byte_count, width=width,
                          height=height, state="ready", updated_at=now)
            # Run the same constraints before issuing UPDATE to return a stable
            # domain error rather than exposing a dialect-specific IntegrityError.
            if mime_type not in ("image/jpeg", "image/png", "image/webp") or not 1 <= byte_count <= 5 * 1024 * 1024 or width <= 0 or height <= 0:
                raise StorageError("INVALID_IMAGE")
            db.execute(t.update().where(t.c.id == image_id).values(**values))
            if image["listing_id"] is not None:
                db.execute(self.t["listings"].update().where(
                    self.t["listings"].c.id == image["listing_id"], self.t["listings"].c.status == "draft"
                ).values(revision=self.t["listings"].c.revision + 1, updated_at=now))
            result = dict(image)
            result.update(values)
        return result

    def attach_image(self, actor_id: str, listing_id: str, image_id: str, position: int) -> dict[str, Any]:
        images, listings = self.t["listing_images"], self.t["listings"]
        now = _now()
        with self.store.transaction() as db:
            listing = db.execute(sa.select(listings.c.author_id, listings.c.status).where(listings.c.id == listing_id).with_for_update()).one_or_none()
            image = db.execute(sa.select(images).where(images.c.id == image_id).with_for_update()).mappings().one_or_none()
            if listing is None or listing.author_id != actor_id or image is None or image["owner_id"] != actor_id:
                raise StorageError("IMAGE_NOT_FOUND")
            if listing.status != "draft":
                raise StorageError("LISTING_NOT_EDITABLE")
            if image["state"] != "ready":
                raise StorageError("IMAGE_NOT_READY")
            if image["listing_id"] not in (None, listing_id):
                raise StorageError("IMAGE_ALREADY_ATTACHED")
            collision = db.execute(sa.select(images.c.id).where(
                images.c.listing_id == listing_id, images.c.position == position,
                images.c.id != image_id, images.c.state != "deleted",
            ).limit(1)).scalar_one_or_none()
            if collision is not None:
                raise StorageError("IMAGE_POSITION_CONFLICT")
            db.execute(images.update().where(images.c.id == image_id).values(listing_id=listing_id, position=position, updated_at=now))
            db.execute(listings.update().where(listings.c.id == listing_id)
                .values(revision=listings.c.revision + 1, updated_at=now))
        return {**dict(image), "listing_id": listing_id, "position": position, "updated_at": now}

    def detach_image(self, actor_id: str, listing_id: str, image_id: str) -> None:
        images, listings = self.t["listing_images"], self.t["listings"]
        with self.store.transaction() as db:
            listing = db.execute(sa.select(listings.c.author_id, listings.c.status).where(listings.c.id == listing_id).with_for_update()).one_or_none()
            image = db.execute(sa.select(images).where(images.c.id == image_id).with_for_update()).mappings().one_or_none()
            if listing is None or listing.author_id != actor_id or image is None or image["owner_id"] != actor_id or image["listing_id"] != listing_id:
                raise StorageError("IMAGE_NOT_FOUND")
            if listing.status != "draft":
                raise StorageError("LISTING_NOT_EDITABLE")
            db.execute(images.update().where(images.c.id == image_id).values(listing_id=None, position=None, updated_at=_now()))
            db.execute(listings.update().where(listings.c.id == listing_id)
                .values(revision=listings.c.revision + 1, updated_at=_now()))

    def delete_image(self, actor_id: str, image_id: str) -> None:
        """Tombstone metadata; the owning upload worker removes the object."""
        images = self.t["listing_images"]
        with self.store.transaction() as db:
            image = db.execute(sa.select(images).where(images.c.id == image_id).with_for_update()).mappings().one_or_none()
            if image is None or image["owner_id"] != actor_id:
                raise StorageError("IMAGE_NOT_FOUND")
            if image["state"] == "deleted":
                return
            if image["listing_id"] is not None:
                listing = db.execute(sa.select(self.t["listings"].c.status, self.t["listings"].c.revision).where(
                    self.t["listings"].c.id == image["listing_id"]
                ).with_for_update()).one_or_none()
                if listing is not None and listing.status != "draft":
                    raise StorageError("IMAGE_NOT_DELETABLE")
                if listing is not None:
                    db.execute(self.t["listings"].update().where(
                        self.t["listings"].c.id == image["listing_id"]
                    ).values(revision=listing.revision + 1, updated_at=_now()))
            db.execute(images.update().where(images.c.id == image_id).values(
                state="deleted", listing_id=None, position=None, updated_at=_now()))
            db.execute(self.t["outbox_events"].insert().values(id=str(uuid4()),
                aggregate_type="listing_image", aggregate_id=image_id,
                event_type="listing_image.delete_requested",
                payload={"image_id": image_id, "object_key": image["object_key"]},
                created_at=_now(), attempts=0))

    def publish_listing(self, actor_id: str, listing_id: str, expected_revision: int) -> dict[str, Any]:
        listings, images = self.t["listings"], self.t["listing_images"]
        now = _now()
        with self.store.transaction() as db:
            listing = db.execute(sa.select(listings).where(listings.c.id == listing_id).with_for_update()).mappings().one_or_none()
            if listing is None or listing["author_id"] != actor_id:
                raise StorageError("LISTING_NOT_FOUND")
            if listing["status"] != "draft":
                raise StorageError("LISTING_NOT_DRAFT")
            if listing["revision"] != expected_revision:
                raise StorageError("REVISION_CONFLICT")
            full_name = self._profile_name(db, actor_id)
            if len(full_name.split()) < 2:
                raise StorageError("PROFILE_NAME_REQUIRED")
            ready = db.execute(sa.select(sa.func.count()).select_from(images).where(
                images.c.listing_id == listing_id, images.c.owner_id == actor_id,
                images.c.state == "ready", images.c.width > 0, images.c.height > 0,
                images.c.byte_count <= 5 * 1024 * 1024,
            )).scalar_one()
            attached = db.execute(sa.select(sa.func.count()).select_from(images).where(images.c.listing_id == listing_id)).scalar_one()
            if not 0 <= ready <= 6 or attached != ready:
                raise StorageError("LISTING_IMAGES_REQUIRED")
            if (not listing["template"] or not listing["title"] or not listing["title"].strip() or
                not listing["description"] or not listing["description"].strip() or
                not listing["pricing_mode"] or listing["amount_minor"] is None):
                raise StorageError("LISTING_FIELDS_REQUIRED")
            if not 1 <= listing["amount_minor"] <= 1_000_000_000:
                raise StorageError("LISTING_AMOUNT_INVALID")
            if listing["template"] == "service" and not listing["service_mode"]:
                raise StorageError("LISTING_FIELDS_REQUIRED")
            if listing["template"] != "service" and listing["service_mode"] is not None:
                raise StorageError("LISTING_FIELDS_INVALID")
            if listing["template"] in ("sale", "rental") and not listing["city_id"]:
                raise StorageError("LISTING_CITY_REQUIRED")
            if listing["template"] == "service" and listing["service_mode"] in ("local", "hybrid") and not listing["city_id"]:
                raise StorageError("LISTING_CITY_REQUIRED")
            db.execute(listings.update().where(listings.c.id == listing_id).values(
                status="published", revision=expected_revision + 1, updated_at=now, published_at=now
            ))
            event = self.t["outbox_events"]
            db.execute(event.insert().values(id=str(uuid4()), aggregate_type="listing", aggregate_id=listing_id,
                event_type="listing.published", payload={"listing_id": listing_id, "author_id": actor_id}, created_at=now, attempts=0))
            result = dict(listing)
            result.update(status="published", revision=expected_revision + 1, updated_at=now, published_at=now)
        return result

    def archive_listing(self, actor_id: str, listing_id: str, expected_revision: int) -> dict[str, Any]:
        t = self.t["listings"]
        now = _now()
        with self.store.transaction() as db:
            listing = db.execute(sa.select(t).where(t.c.id == listing_id).with_for_update()).mappings().one_or_none()
            if listing is None or listing["author_id"] != actor_id:
                raise StorageError("LISTING_NOT_FOUND")
            if listing["revision"] != expected_revision:
                raise StorageError("REVISION_CONFLICT")
            db.execute(t.update().where(t.c.id == listing_id).values(status="archived", revision=expected_revision + 1, updated_at=now, archived_at=now))
            result = dict(listing)
            result.update(status="archived", revision=expected_revision + 1, updated_at=now, archived_at=now)
        return result

    def get_listing(self, actor_id: str | None, listing_id: str) -> dict[str, Any]:
        t = self.t["listings"]
        with (self.store.read_session() if hasattr(self.store,"read_session") else Session(self.store.engine)) as db:
            row = db.execute(sa.select(t).where(t.c.id == listing_id)).mappings().one_or_none()
            if row is None or (row["status"] != "published" and row["author_id"] != actor_id):
                raise StorageError("LISTING_NOT_FOUND")
            result = dict(row)
            result["images"] = [dict(image) for image in db.execute(sa.select(self.t["listing_images"]).where(
                self.t["listing_images"].c.listing_id == listing_id,
                self.t["listing_images"].c.state == "ready",
            ).order_by(self.t["listing_images"].c.position, self.t["listing_images"].c.id)).mappings().all()]
            return result

    def list_listings(self, *, actor_id: str | None = None, mine: bool = False,
                      city_id: str | None = None, template: str | None = None,
                      service_mode: str | None = None, before: tuple[datetime, str] | None = None,
                      limit: int = 50) -> list[dict[str, Any]]:
        if not 1 <= limit <= 100 or (mine and not actor_id):
            raise StorageError("INVALID_LISTING_QUERY")
        t = self.t["listings"]
        query = sa.select(t)
        if mine:
            query = query.where(t.c.author_id == actor_id)
        else:
            query = query.where(t.c.status == "published")
        if city_id is not None:
            query = query.where(sa.or_(t.c.city_id == city_id,
                sa.and_(t.c.template == "service", t.c.service_mode == "remote")))
        if template is not None:
            query = query.where(t.c.template == template)
        if service_mode is not None:
            query = query.where(t.c.service_mode == service_mode)
        if before is not None:
            stamp, identifier = before
            query = query.where(sa.or_(t.c.updated_at < stamp, sa.and_(t.c.updated_at == stamp, t.c.id < identifier)))
        with Session(self.store.engine) as db:
            return [dict(row) for row in db.execute(query.order_by(t.c.updated_at.desc(), t.c.id.desc()).limit(limit)).mappings().all()]

    @staticmethod
    def _canonical_pair(actor_a: str, actor_b: str) -> tuple[str, str]:
        if not actor_a or not actor_b or actor_a == actor_b:
            raise StorageError("INVALID_CONVERSATION_PARTICIPANTS")
        return tuple(sorted((actor_a, actor_b)))

    def _find_or_create_conversation(self, db: Session, listing_id: str | None, actor_a: str, actor_b: str) -> dict[str, Any]:
        low, high = self._canonical_pair(actor_a, actor_b)
        conv = self.t["conversations"]
        row = db.execute(sa.select(conv).where(
            conv.c.listing_id.is_not_distinct_from(listing_id),
            conv.c.low_user_id == low, conv.c.high_user_id == high,
        ).with_for_update()).mappings().one_or_none()
        if row is not None:
            return dict(row)
        now, conversation_id = _now(), str(uuid4())
        db.execute(conv.insert().values(id=conversation_id, listing_id=listing_id, low_user_id=low, high_user_id=high,
            last_seq=0, created_at=now, last_activity=now))
        members = self.t["conversation_members"]
        db.execute(members.insert(), [
            dict(conversation_id=conversation_id, user_id=low, last_read_seq=0, joined_at=now),
            dict(conversation_id=conversation_id, user_id=high, last_read_seq=0, joined_at=now),
        ])
        return dict(id=conversation_id, listing_id=listing_id, low_user_id=low, high_user_id=high,
                    last_seq=0, created_at=now, last_activity=now)

    def open_listing_conversation(self, actor_id: str, listing_id: str) -> dict[str, Any]:
        listings = self.t["listings"]
        with self.store.transaction() as db:
            listing = db.execute(sa.select(listings).where(listings.c.id == listing_id).with_for_update()).mappings().one_or_none()
            if listing is None or listing["status"] != "published":
                raise StorageError("LISTING_NOT_AVAILABLE")
            if listing["author_id"] == actor_id:
                raise StorageError("CANNOT_CONTACT_SELF")
            return self._find_or_create_conversation(db, listing_id, actor_id, listing["author_id"])

    def open_deal_conversation(self, actor_id: str, deal_id: str) -> dict[str, Any]:
        deals = self.t["deals"]
        with self.store.transaction() as db:
            deal = db.execute(sa.select(deals.c.creator_id, deals.c.recipient_id, deals.c.sent_at).where(deals.c.id == deal_id).with_for_update()).one_or_none()
            if deal is None or actor_id not in (deal.creator_id, deal.recipient_id) or not deal.recipient_id:
                raise StorageError("DEAL_NOT_FOUND")
            if actor_id != deal.creator_id and deal.sent_at is None:
                raise StorageError("DEAL_NOT_FOUND")
            conv, links = self.t["conversations"], self.t["conversation_deals"]
            existing = db.execute(sa.select(conv).join(links, links.c.conversation_id == conv.c.id)
                                  .where(links.c.deal_id == deal_id)).mappings().one_or_none()
            if existing is not None:
                if {existing["low_user_id"], existing["high_user_id"]} != {deal.creator_id, deal.recipient_id}:
                    raise StorageError("DEAL_NOT_FOUND")
                return dict(existing)
            conversation = self._find_or_create_conversation(db, None, deal.creator_id, deal.recipient_id)
            db.execute(links.insert().values(conversation_id=conversation["id"], deal_id=deal_id, created_at=_now()))
            return conversation

    def send_message(self, actor_id: str, conversation_id: str, client_message_id: str,
                     text: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        if not client_message_id or len(client_message_id) > 128 or not isinstance(text, str) or not text.strip():
            raise StorageError("INVALID_MESSAGE")
        t, conv, members = self.t["conversation_messages"], self.t["conversations"], self.t["conversation_members"]
        fingerprint = message_fingerprint("text", text, payload)
        now = _now()
        with self.store.transaction() as db:
            row = db.execute(sa.select(conv).where(conv.c.id == conversation_id).with_for_update()).mappings().one_or_none()
            if row is None or not self._actor_is_member(db, members, conversation_id, actor_id):
                raise StorageError("CONVERSATION_NOT_FOUND")
            prior = db.execute(sa.select(t).where(t.c.conversation_id == conversation_id,
                t.c.sender_id == actor_id, t.c.client_message_id == client_message_id)).mappings().one_or_none()
            if prior is not None:
                if prior["fingerprint"] != fingerprint:
                    raise StorageError("IDEMPOTENCY_CONFLICT")
                return dict(prior)
            seq = row["last_seq"] + 1
            message_id = str(uuid4())
            result = dict(id=message_id, conversation_id=conversation_id, seq=seq, sender_id=actor_id,
                kind="text", text=text, payload=payload, client_message_id=client_message_id,
                fingerprint=fingerprint, created_at=now)
            db.execute(t.insert().values(**result))
            db.execute(conv.update().where(conv.c.id == conversation_id).values(last_seq=seq, last_activity=now))
            self.mark_assistant_sessions_stale(db, conversation_id, seq)
            db.execute(self.t["chat_extractions"].update().where(
                self.t["chat_extractions"].c.session_id.in_(
                    sa.select(self.t["assistant_sessions"].c.id).where(
                        self.t["assistant_sessions"].c.conversation_id == conversation_id,
                        self.t["assistant_sessions"].c.source_max_seq < seq,
                    )
                ), self.t["chat_extractions"].c.state.in_(("pending", "completed"))
            ).values(state="stale", updated_at=now))
            db.execute(self.t["outbox_events"].insert().values(id=str(uuid4()), aggregate_type="conversation",
                aggregate_id=conversation_id, event_type="conversation.message.created",
                payload={"conversation_id": conversation_id, "message_id": message_id, "seq": seq}, created_at=now, attempts=0))
        return result

    def mark_read(self, actor_id: str, conversation_id: str, last_read_seq: int) -> int:
        members, conv = self.t["conversation_members"], self.t["conversations"]
        with self.store.transaction() as db:
            row = db.execute(sa.select(members.c.last_read_seq, conv.c.last_seq).join(
                conv, conv.c.id == members.c.conversation_id
            ).where(members.c.conversation_id == conversation_id, members.c.user_id == actor_id).with_for_update()).one_or_none()
            if row is None:
                raise StorageError("CONVERSATION_NOT_FOUND")
            if last_read_seq > row.last_seq:
                raise StorageError("INVALID_READ_CURSOR")
            if last_read_seq > row.last_read_seq:
                db.execute(members.update().where(members.c.conversation_id == conversation_id, members.c.user_id == actor_id)
                    .values(last_read_seq=last_read_seq))
            return max(row.last_read_seq, last_read_seq)

    def list_messages(self, actor_id: str, conversation_id: str, before_seq: int | None = None,
                      limit: int = 50) -> list[dict[str, Any]]:
        if not 1 <= limit <= 100:
            raise StorageError("INVALID_PAGE_SIZE")
        messages, members = self.t["conversation_messages"], self.t["conversation_members"]
        with Session(self.store.engine) as db:
            if not self._actor_is_member(db, members, conversation_id, actor_id):
                raise StorageError("CONVERSATION_NOT_FOUND")
            query = sa.select(messages).where(messages.c.conversation_id == conversation_id)
            if before_seq is not None:
                query = query.where(messages.c.seq < before_seq)
            rows = db.execute(query.order_by(messages.c.seq.desc()).limit(limit)).mappings().all()
            return [dict(row) for row in reversed(rows)]

    def create_assistant_session(self, actor_id: str, conversation_id: str, source_max_seq: int,
                                 source_message_ids: list[str]) -> dict[str, Any]:
        sessions, conv, members = self.t["assistant_sessions"], self.t["conversations"], self.t["conversation_members"]
        message_table = self.t["conversation_messages"]
        now = _now()
        with self.store.transaction() as db:
            row = db.execute(sa.select(conv.c.last_seq, conv.c.listing_id).where(conv.c.id == conversation_id).with_for_update()).one_or_none()
            if row is None or not self._actor_is_member(db, members, conversation_id, actor_id):
                raise StorageError("CONVERSATION_NOT_FOUND")
            if source_max_seq < 0 or source_max_seq > row.last_seq:
                raise StorageError("INVALID_SOURCE_CURSOR")
            if len(source_message_ids) > 1000 or len(source_message_ids) != len(set(source_message_ids)):
                raise StorageError("INVALID_SOURCE_MESSAGES")
            source_rows = db.execute(sa.select(message_table).where(
                message_table.c.conversation_id == conversation_id,
                message_table.c.id.in_(source_message_ids) if source_message_ids else sa.false(),
            ).order_by(message_table.c.seq)).mappings().all()
            if len(source_rows) != len(source_message_ids) or any(message["seq"] > source_max_seq for message in source_rows):
                raise StorageError("INVALID_SOURCE_MESSAGES")
            listing_snapshot = None
            if row.listing_id is not None:
                listing = db.execute(sa.select(self.t["listings"]).where(
                    self.t["listings"].c.id == row.listing_id
                )).mappings().one()
                listing_snapshot = {key: listing[key] for key in (
                    "id", "template", "title", "description", "pricing_mode", "amount_minor",
                    "city_id", "service_mode", "revision", "status")}
            source_snapshot = dict(listing=listing_snapshot, messages=[dict(
                id=message["id"], seq=message["seq"], sender_id=message["sender_id"],
                kind=message["kind"], text=message["text"], payload=message["payload"],
                created_at=_iso_utc(message["created_at"]),
            ) for message in source_rows])
            snapshot_bytes = json.dumps(source_snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            digest = sha256(snapshot_bytes).hexdigest()
            existing = db.execute(sa.select(sessions).where(sessions.c.owner_id == actor_id,
                sessions.c.conversation_id == conversation_id, sessions.c.status == "active").with_for_update()).mappings().one_or_none()
            if existing is not None:
                linked_id = (existing["draft"] or {}).get("deal_id")
                linked_deal = self.store.get(db, "deal:" + linked_id) if linked_id else None
                if linked_id and (not linked_deal or linked_deal.get("deleted_at")):
                    # Retain the old snapshot for audit, but release the unique active
                    # session slot. The conversation lock serializes a fresh creation.
                    db.execute(sessions.update().where(sessions.c.id == existing["id"]).values(
                        status="abandoned", revision=existing["revision"] + 1, updated_at=now))
                else:
                    return dict(existing)
            session_id = str(uuid4())
            result = dict(id=session_id, owner_id=actor_id, conversation_id=conversation_id,
                source_max_seq=source_max_seq, source_hash=digest, source_snapshot=source_snapshot,
                status="active", draft={}, revision=1, active_question=None,
                is_stale=source_max_seq < row.last_seq,
                created_at=now, updated_at=now)
            db.execute(sessions.insert().values(**result))
        return result

    def update_assistant_draft(self, actor_id: str, session_id: str, expected_revision: int,
                               draft: dict[str, Any], active_question: dict[str, Any] | None) -> dict[str, Any]:
        t = self.t["assistant_sessions"]
        now = _now()
        with self.store.transaction() as db:
            row = db.execute(sa.select(t).where(t.c.id == session_id).with_for_update()).mappings().one_or_none()
            if row is None or row["owner_id"] != actor_id:
                raise StorageError("ASSISTANT_SESSION_NOT_FOUND")
            if row["status"] != "active":
                raise StorageError("ASSISTANT_SESSION_NOT_ACTIVE")
            if row["revision"] != expected_revision:
                raise StorageError("REVISION_CONFLICT")
            db.execute(t.update().where(t.c.id == session_id).values(draft=draft,
                active_question=active_question, revision=expected_revision + 1, updated_at=now))
            result = dict(row)
            result.update(draft=draft, active_question=active_question, revision=expected_revision + 1, updated_at=now)
        return result

    def add_assistant_message(self, actor_id: str, session_id: str, role: str, text: str,
                              payload: dict[str, Any] | None = None) -> dict[str, Any]:
        sessions, messages = self.t["assistant_sessions"], self.t["assistant_messages"]
        if role not in ("user", "assistant", "system"):
            raise StorageError("INVALID_ASSISTANT_ROLE")
        now = _now()
        with self.store.transaction() as db:
            session = db.execute(sa.select(sessions).where(sessions.c.id == session_id).with_for_update()).mappings().one_or_none()
            if session is None or session["owner_id"] != actor_id:
                raise StorageError("ASSISTANT_SESSION_NOT_FOUND")
            if session["status"] != "active":
                raise StorageError("ASSISTANT_SESSION_NOT_ACTIVE")
            current = db.execute(sa.select(sa.func.coalesce(sa.func.max(messages.c.seq), 0)).where(messages.c.session_id == session_id)).scalar_one()
            result = dict(id=str(uuid4()), session_id=session_id, seq=current + 1, role=role,
                text=text, payload=payload, created_at=now)
            db.execute(messages.insert().values(**result))
        return result

    def list_assistant_messages(self, actor_id: str, session_id: str, before_seq: int | None = None,
                                limit: int = 100) -> list[dict[str, Any]]:
        if not 1 <= limit <= 200:
            raise StorageError("INVALID_PAGE_SIZE")
        sessions, messages = self.t["assistant_sessions"], self.t["assistant_messages"]
        with Session(self.store.engine) as db:
            owner = db.execute(sa.select(sessions.c.id).where(
                sessions.c.id == session_id, sessions.c.owner_id == actor_id
            )).scalar_one_or_none()
            if owner is None:
                raise StorageError("ASSISTANT_SESSION_NOT_FOUND")
            query = sa.select(messages).where(messages.c.session_id == session_id)
            if before_seq is not None:
                query = query.where(messages.c.seq < before_seq)
            rows = db.execute(query.order_by(messages.c.seq.desc()).limit(limit)).mappings().all()
            return [dict(row) for row in reversed(rows)]

    def add_extraction(self, actor_id: str, session_id: str, expected_session_revision: int,
                       source_max_seq: int,
                       source_message_ids: list[str], field_sources: dict[str, Any],
                       model_version: str, prompt_version: str, schema_version: str,
                       conflicts: list[Any] | None = None, missing_fields: list[str] | None = None,
                       result: dict[str, Any] | None = None, state: str = "completed") -> dict[str, Any]:
        sessions, extractions = self.t["assistant_sessions"], self.t["chat_extractions"]
        if state not in ("pending", "completed", "failed", "stale"):
            raise StorageError("INVALID_EXTRACTION_STATE")
        now = _now()
        with self.store.transaction() as db:
            session = db.execute(sa.select(sessions).where(sessions.c.id == session_id).with_for_update()).mappings().one_or_none()
            if session is None or session["owner_id"] != actor_id:
                raise StorageError("ASSISTANT_SESSION_NOT_FOUND")
            if session["status"] != "active":
                raise StorageError("ASSISTANT_SESSION_NOT_ACTIVE")
            if session["revision"] != expected_session_revision:
                raise StorageError("REVISION_CONFLICT")
            latest = db.execute(sa.select(self.t["conversations"].c.last_seq).where(
                self.t["conversations"].c.id == session["conversation_id"]
            )).scalar_one()
            if source_max_seq > latest:
                raise StorageError("INVALID_SOURCE_CURSOR")
            source_messages = self.t["conversation_messages"]
            if len(source_message_ids) != len(set(source_message_ids)):
                raise StorageError("INVALID_SOURCE_MESSAGES")
            valid = db.execute(sa.select(sa.func.count()).select_from(source_messages).where(
                source_messages.c.conversation_id == session["conversation_id"],
                source_messages.c.id.in_(source_message_ids) if source_message_ids else sa.false(),
                source_messages.c.seq <= source_max_seq,
            )).scalar_one()
            if valid != len(source_message_ids):
                raise StorageError("INVALID_SOURCE_MESSAGES")
            snapshot_messages = [dict(id=message["id"], seq=message["seq"], sender_id=message["sender_id"],
                kind=message["kind"], text=message["text"], payload=message["payload"],
                created_at=_iso_utc(message["created_at"])) for message in db.execute(
                    sa.select(source_messages).where(source_messages.c.conversation_id == session["conversation_id"],
                        source_messages.c.id.in_(source_message_ids) if source_message_ids else sa.false())
                    .order_by(source_messages.c.seq)).mappings().all()]
            new_snapshot = {"listing": session["source_snapshot"].get("listing"), "messages": snapshot_messages}
            new_hash = sha256(json.dumps(new_snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()
            revision = db.execute(sa.select(sa.func.coalesce(sa.func.max(extractions.c.revision), 0)).where(extractions.c.session_id == session_id)).scalar_one() + 1
            result_row = dict(id=str(uuid4()), session_id=session_id, revision=revision,
                source_max_seq=source_max_seq, source_message_ids=source_message_ids,
                field_sources=field_sources, conflicts=conflicts or [], missing_fields=missing_fields or [],
                model_version=model_version, prompt_version=prompt_version,
                schema_version=schema_version, state=state, result=result,
                created_at=now, updated_at=now)
            db.execute(extractions.insert().values(**result_row))
            db.execute(sessions.update().where(sessions.c.id == session_id).values(
                source_max_seq=source_max_seq, source_snapshot=new_snapshot, source_hash=new_hash,
                is_stale=source_max_seq < latest, revision=session["revision"] + 1, updated_at=now))
        return result_row

    def complete_assistant_session(self, actor_id: str, session_id: str, expected_revision: int) -> dict[str, Any]:
        t = self.t["assistant_sessions"]
        now = _now()
        with self.store.transaction() as db:
            row = db.execute(sa.select(t).where(t.c.id == session_id).with_for_update()).mappings().one_or_none()
            if row is None or row["owner_id"] != actor_id:
                raise StorageError("ASSISTANT_SESSION_NOT_FOUND")
            if row["status"] != "active":
                raise StorageError("ASSISTANT_SESSION_NOT_ACTIVE")
            if row["revision"] != expected_revision:
                raise StorageError("REVISION_CONFLICT")
            db.execute(t.update().where(t.c.id == session_id).values(
                status="complete", active_question=None, revision=expected_revision + 1, updated_at=now))
            result = dict(row)
            result.update(status="complete", active_question=None, revision=expected_revision + 1, updated_at=now)
        return result

    def get_assistant_session(self, actor_id: str, session_id: str) -> dict[str, Any]:
        t = self.t["assistant_sessions"]
        with Session(self.store.engine) as db:
            row = db.execute(sa.select(t).where(t.c.id == session_id, t.c.owner_id == actor_id)).mappings().one_or_none()
            if row is None:
                raise StorageError("ASSISTANT_SESSION_NOT_FOUND")
            return dict(row)

    def list_conversations(self, actor_id: str, before: tuple[datetime, str] | None = None,
                           limit: int = 50) -> list[dict[str, Any]]:
        if not 1 <= limit <= 100:
            raise StorageError("INVALID_PAGE_SIZE")
        conv, members = self.t["conversations"], self.t["conversation_members"]
        messages = self.t["conversation_messages"]
        unread = sa.select(sa.func.count()).select_from(messages).where(
            messages.c.conversation_id == conv.c.id, messages.c.seq > members.c.last_read_seq,
            sa.or_(messages.c.sender_id != actor_id, messages.c.sender_id.is_(None))
        ).correlate(conv, members).scalar_subquery()
        query = sa.select(conv, members.c.last_read_seq, unread.label("unread_count")).join(
            members, members.c.conversation_id == conv.c.id).where(members.c.user_id == actor_id)
        if before is not None:
            stamp, identifier = before
            query = query.where(sa.or_(conv.c.last_activity < stamp, sa.and_(conv.c.last_activity == stamp, conv.c.id < identifier)))
        with Session(self.store.engine) as db:
            rows = db.execute(query.order_by(conv.c.last_activity.desc(), conv.c.id.desc()).limit(limit)).mappings().all()
            return [dict(row, unread=bool(row["unread_count"])) for row in rows]

    def mark_assistant_sessions_stale(self, db: Session, conversation_id: str, new_seq: int) -> int:
        """Mark snapshots stale in the same transaction that inserts a new chat message."""
        sessions = self.t["assistant_sessions"]
        result = db.execute(sessions.update().where(sessions.c.conversation_id == conversation_id,
            sessions.c.status == "active", sessions.c.source_max_seq < new_seq,
            sessions.c.is_stale.is_(False)).values(is_stale=True, updated_at=_now()))
        return result.rowcount or 0

    def add_system_event(self, conversation_id: str, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Append a server-created event and its outbox row atomically."""
        if not event_type or len(event_type) > 128:
            raise StorageError("INVALID_SYSTEM_EVENT")
        conv, messages = self.t["conversations"], self.t["conversation_messages"]
        now = _now()
        with self.store.transaction() as db:
            conversation = db.execute(sa.select(conv).where(conv.c.id == conversation_id).with_for_update()).mappings().one_or_none()
            if conversation is None:
                raise StorageError("CONVERSATION_NOT_FOUND")
            seq = conversation["last_seq"] + 1
            message_id = str(uuid4())
            event_payload = {"event_type": event_type, "data": payload}
            result = dict(id=message_id, conversation_id=conversation_id, seq=seq,
                sender_id=None, kind="system", text=None, payload=event_payload,
                client_message_id=None, fingerprint=None, created_at=now)
            db.execute(messages.insert().values(**result))
            db.execute(conv.update().where(conv.c.id == conversation_id).values(last_seq=seq, last_activity=now))
            self.mark_assistant_sessions_stale(db, conversation_id, seq)
            db.execute(self.t["outbox_events"].insert().values(id=str(uuid4()), aggregate_type="conversation",
                aggregate_id=conversation_id, event_type=event_type,
                payload={"conversation_id": conversation_id, "message_id": message_id, "seq": seq},
                created_at=now, attempts=0))
        return result

    def list_unattached_uploads(self, created_before: datetime, limit: int = 100) -> list[dict[str, Any]]:
        """Return cleanup candidates; the caller owns TTL policy and object deletion."""
        if not 1 <= limit <= 1000:
            raise StorageError("INVALID_PAGE_SIZE")
        images = self.t["listing_images"]
        with Session(self.store.engine) as db:
            rows = db.execute(sa.select(images).where(images.c.listing_id.is_(None),
                images.c.state.in_(("pending", "ready")), images.c.created_at < created_before)
                .order_by(images.c.created_at, images.c.id).limit(limit)).mappings().all()
            return [dict(row) for row in rows]


    def reopen_listing(self, actor_id: str, listing_id: str, expected_revision: int) -> dict[str, Any]:
        t = self.t["listings"]
        with self.store.transaction() as db:
            row = db.execute(sa.select(t).where(t.c.id == listing_id).with_for_update()).mappings().one_or_none()
            if row is None or row["author_id"] != actor_id:
                raise StorageError("LISTING_NOT_FOUND")
            if row["revision"] != expected_revision:
                raise StorageError("REVISION_CONFLICT")
            values = dict(status="draft", revision=expected_revision + 1, updated_at=_now())
            db.execute(t.update().where(t.c.id == listing_id).values(**values))
            return {**dict(row), **values}

    def link_conversation_deal(self, actor_id: str, conversation_id: str, deal_id: str) -> None:
        with self.store.transaction() as db:
            conv = db.execute(sa.select(self.t["conversations"]).where(self.t["conversations"].c.id == conversation_id)).mappings().one_or_none()
            deal = db.execute(sa.select(self.t["deals"]).where(self.t["deals"].c.id == deal_id)).mappings().one_or_none()
            if conv is None or deal is None or actor_id != deal["creator_id"] or actor_id not in (conv["low_user_id"], conv["high_user_id"]):
                raise StorageError("DEAL_NOT_FOUND")
            if deal["recipient_id"] and deal["recipient_id"] not in (conv["low_user_id"], conv["high_user_id"]):
                raise StorageError("DEAL_NOT_FOUND")
            links = self.t["conversation_deals"]
            existing = db.scalar(sa.select(links.c.conversation_id).where(links.c.deal_id == deal_id))
            if existing is None:
                db.execute(links.insert().values(conversation_id=conversation_id, deal_id=deal_id, created_at=_now()))
            elif existing != conversation_id:
                raise StorageError("DEAL_CONVERSATION_CONFLICT")
