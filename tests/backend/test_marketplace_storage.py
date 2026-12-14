from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Barrier

import pytest
import sqlalchemy as sa

from backend.marketplace_storage import MarketplaceStorage, StorageError
from backend.storage import Record, Store, User


@pytest.fixture
def marketplace(database_url):
    store = Store(database_url)
    store.initialize()
    api = MarketplaceStorage(store)
    with store.transaction() as db:
        db.add_all([
            User(id="alice", login="alice", password_hash="test"),
            User(id="bob", login="bob", password_hash="test"),
            User(id="mallory", login="mallory", password_hash="test"),
        ])
        db.add(Record(id="profile:alice", kind="profile", data={"full_name": "Иванов Иван"}))
        db.add(Record(id="profile:bob", kind="profile", data={"full_name": "Петров Пётр"}))
    try:
        yield api, store
    finally:
        store.engine.dispose()


def make_listing(api, *, author="alice", template="sale", city_id="ekb", service_mode=None):
    return api.create_listing(author, {
        "template": template,
        "title": "Велосипед",
        "description": "В хорошем состоянии",
        "pricing_mode": "fixed",
        "amount_minor": 150000,
        "city_id": city_id,
        "service_mode": service_mode,
    })


def add_photo(api, author="alice", listing_id=None, position=0):
    pending = api.add_uploaded_image(author, f"objects/{author}/{listing_id or 'upload'}-{position}.jpg",
        "image/jpeg", 1024, None, None, listing_id=listing_id, position=position)
    return api.complete_image_upload(author, pending["id"], "image/jpeg", 1024, 800, 600)


def publish(api, listing, author="alice"):
    add_photo(api, author, listing["id"])
    current = api.get_listing(author, listing["id"])
    return api.publish_listing(author, listing["id"], current["revision"])


def test_listing_publish_requires_profile_and_owned_ready_image(marketplace):
    api, store = marketplace
    listing = make_listing(api)
    add_photo(api, listing_id=listing["id"])
    with store.transaction() as db:
        db.delete(db.get(Record, "profile:alice"))
    current_revision = api.get_listing("alice", listing["id"])["revision"]
    with pytest.raises(StorageError, match="PROFILE_NAME_REQUIRED"):
        api.publish_listing("alice", listing["id"], current_revision)
    with store.transaction() as db:
        db.add(Record(id="profile:alice", kind="profile", data={"full_name": "Иванов Иван"}))
    published = api.publish_listing("alice", listing["id"], current_revision)
    assert published["status"] == "published" and published["revision"] == current_revision + 1
    with pytest.raises(StorageError, match="LISTING_NOT_DRAFT"):
        api.publish_listing("alice", listing["id"], current_revision)
    with pytest.raises(StorageError, match="LISTING_NOT_EDITABLE"):
        api.update_draft("alice", listing["id"], 1, {"title": "Новая версия"})


def test_listing_publish_rejects_more_than_six_images(marketplace):
    api, _ = marketplace
    listing = make_listing(api)
    for position in range(7):
        add_photo(api, listing_id=listing["id"], position=position)
    current = api.get_listing("alice", listing["id"])
    with pytest.raises(StorageError, match="LISTING_IMAGES_REQUIRED"):
        api.publish_listing("alice", listing["id"], current["revision"])


def test_image_owner_and_pending_state_are_checked(marketplace):
    api, _ = marketplace
    listing = make_listing(api)
    image = api.add_uploaded_image("bob", "objects/bob/pending", "image/jpeg", 100, None, None)
    with pytest.raises(StorageError, match="IMAGE_NOT_FOUND"):
        api.attach_image("alice", listing["id"], image["id"], 0)
    own_image = api.add_uploaded_image("alice", "objects/alice/pending", "image/jpeg", 100, None, None)
    with pytest.raises(StorageError, match="IMAGE_NOT_READY"):
        api.attach_image("alice", listing["id"], own_image["id"], 0)
    with pytest.raises(StorageError, match="INVALID_IMAGE"):
        api.complete_image_upload("alice", own_image["id"], "image/svg+xml", 100, 20, 20)
    ready = api.complete_image_upload("bob", image["id"], "image/jpeg", 100, 20, 20)
    assert ready["state"] == "ready"
    with pytest.raises(StorageError, match="INVALID_IMAGE"):
        api.add_uploaded_image("alice", "objects/alice/bad", "image/svg+xml", 100, 20, 20)


def test_listing_revision_archive_keeps_conversation(marketplace):
    api, _ = marketplace
    listing = publish(api, make_listing(api))
    conversation = api.open_listing_conversation("bob", listing["id"])
    archived = api.archive_listing("alice", listing["id"], listing["revision"])
    assert archived["status"] == "archived"
    assert api.list_conversations("bob")[0]["id"] == conversation["id"]
    with pytest.raises(StorageError, match="LISTING_NOT_AVAILABLE"):
        api.open_listing_conversation("bob", listing["id"])


def test_open_listing_conversation_is_reused_concurrently(marketplace):
    api, _ = marketplace
    listing = publish(api, make_listing(api))
    with ThreadPoolExecutor(max_workers=8) as pool:
        conversations = list(pool.map(lambda _: api.open_listing_conversation("bob", listing["id"]), range(16)))
    assert len({conversation["id"] for conversation in conversations}) == 1
    assert conversations[0]["low_user_id"] == "alice"
    assert conversations[0]["high_user_id"] == "bob"


def test_concurrent_messages_allocate_unique_monotonic_sequences(marketplace):
    api, _ = marketplace
    listing = publish(api, make_listing(api))
    conversation = api.open_listing_conversation("bob", listing["id"])
    with ThreadPoolExecutor(max_workers=8) as pool:
        rows = list(pool.map(lambda number: api.send_message("bob", conversation["id"],
            f"client-{number}", f"message {number}"), range(12)))
    assert sorted(row["seq"] for row in rows) == list(range(1, 13))


def test_message_idempotency_seq_read_cursor_and_membership(marketplace):
    api, _ = marketplace
    listing = publish(api, make_listing(api))
    conversation = api.open_listing_conversation("bob", listing["id"])
    conversation_id = conversation["id"]
    first = api.send_message("bob", conversation_id, "client-1", "Здравствуйте")
    retry = api.send_message("bob", conversation_id, "client-1", "Здравствуйте")
    assert retry["id"] == first["id"] and retry["seq"] == 1
    with pytest.raises(StorageError, match="IDEMPOTENCY_CONFLICT"):
        api.send_message("bob", conversation_id, "client-1", "Другой текст")
    second = api.send_message("alice", conversation_id, "client-2", "Добрый день")
    assert second["seq"] == 2
    assert [row["seq"] for row in api.list_messages("alice", conversation_id, limit=1)] == [2]
    assert [row["seq"] for row in api.list_messages("alice", conversation_id, before_seq=2)] == [1]
    assert api.mark_read("alice", conversation_id, 2) == 2
    assert api.mark_read("alice", conversation_id, 1) == 2
    with pytest.raises(StorageError, match="INVALID_READ_CURSOR"):
        api.mark_read("alice", conversation_id, 3)
    with pytest.raises(StorageError, match="CONVERSATION_NOT_FOUND"):
        api.list_messages("mallory", conversation_id)


def test_assistant_snapshot_is_private_and_reanalysis_preserves_draft(marketplace):
    api, _ = marketplace
    listing = publish(api, make_listing(api))
    conversation = api.open_listing_conversation("bob", listing["id"])
    message = api.send_message("alice", conversation["id"], "client-1", "Цена 1500 рублей")
    session = api.create_assistant_session("bob", conversation["id"], 1, [message["id"]])
    assert session["source_snapshot"]["messages"][0]["text"] == "Цена 1500 рублей"
    assistant_message = api.add_assistant_message("bob", session["id"], "user", "Подготовить черновик")
    assert api.list_assistant_messages("bob", session["id"])[0]["id"] == assistant_message["id"]
    with pytest.raises(StorageError, match="ASSISTANT_SESSION_NOT_FOUND"):
        api.get_assistant_session("alice", session["id"])
    with pytest.raises(StorageError, match="ASSISTANT_SESSION_NOT_FOUND"):
        api.add_assistant_message("alice", session["id"], "user", "secret")
    with pytest.raises(StorageError, match="ASSISTANT_SESSION_NOT_FOUND"):
        api.list_assistant_messages("alice", session["id"])
    extraction = api.add_extraction("bob", session["id"], 1, 1, [message["id"]],
        {"price": {"message_id": message["id"]}}, "model-v1", "prompt-v1", "schema-v1",
        result={"price_minor": 150000})
    assert extraction["revision"] == 1
    draft = api.update_assistant_draft("bob", session["id"], 2,
        {"price_minor": 150000, "manual_note": "согласовано"}, {"field": "date"})
    assert draft["revision"] == 3
    new_message = api.send_message("alice", conversation["id"], "client-2", "Можно забрать завтра")
    stale = api.get_assistant_session("bob", session["id"])
    assert stale["is_stale"] is True
    assert stale["draft"]["manual_note"] == "согласовано"
    with api.store.engine.connect() as db:
        extraction_state = db.execute(sa.select(api.t["chat_extractions"].c.state).where(
            api.t["chat_extractions"].c.id == extraction["id"])).scalar_one()
    assert extraction_state == "stale"
    reopened = api.create_assistant_session("bob", conversation["id"], 2, [message["id"], new_message["id"]])
    assert reopened["id"] == session["id"]
    assert reopened["draft"]["manual_note"] == "согласовано"
    updated = api.add_extraction("bob", session["id"], 3, 2,
        [message["id"], new_message["id"]], {"price": {"message_id": message["id"]}},
        "model-v2", "prompt-v2", "schema-v1", result={"price_minor": 150000})
    refreshed = api.get_assistant_session("bob", session["id"])
    assert updated["revision"] == 2
    assert refreshed["revision"] == 4 and refreshed["is_stale"] is False
    assert refreshed["draft"]["manual_note"] == "согласовано"


def test_assistant_session_rejects_foreign_source_ids(marketplace):
    api, _ = marketplace
    listing = publish(api, make_listing(api))
    conversation = api.open_listing_conversation("bob", listing["id"])
    foreign = api.send_message("alice", conversation["id"], "client-1", "Only this chat")
    with pytest.raises(StorageError, match="INVALID_SOURCE_MESSAGES"):
        api.create_assistant_session("bob", conversation["id"], 1, ["missing-message-id"])
    with pytest.raises(StorageError, match="CONVERSATION_NOT_FOUND"):
        api.create_assistant_session("mallory", conversation["id"], 1, [foreign["id"]])


def test_concurrent_assistant_session_open_returns_same_active_session(marketplace):
    api, _ = marketplace
    listing = publish(api, make_listing(api))
    conversation = api.open_listing_conversation("bob", listing["id"])
    message = api.send_message("alice", conversation["id"], "client-1", "Условия в переписке")
    with ThreadPoolExecutor(max_workers=8) as pool:
        sessions = list(pool.map(lambda _: api.create_assistant_session("bob", conversation["id"], 1, [message["id"]]), range(16)))
    assert len({session["id"] for session in sessions}) == 1


def test_outbox_failure_rolls_back_system_message_and_sequence(marketplace, monkeypatch):
    from backend import marketplace_storage as module
    api, store = marketplace
    listing = publish(api, make_listing(api))
    conversation = api.open_listing_conversation("bob", listing["id"])
    tables = api.t
    with store.transaction() as db:
        db.execute(tables["outbox_events"].insert().values(id="collision", aggregate_type="test",
            aggregate_id="test", event_type="test", payload={}, attempts=0))
    monkeypatch.setattr(module, "uuid4", lambda: "collision")
    with pytest.raises(sa.exc.IntegrityError):
        api.add_system_event(conversation["id"], "deal.sent", {"deal_id": "deal-1"})
    monkeypatch.undo()
    with store.engine.connect() as db:
        last_seq = db.execute(sa.select(tables["conversations"].c.last_seq).where(
            tables["conversations"].c.id == conversation["id"])).scalar_one()
        messages = db.execute(sa.select(sa.func.count()).select_from(tables["conversation_messages"])
            .where(tables["conversation_messages"].c.conversation_id == conversation["id"])).scalar_one()
    assert last_seq == 0 and messages == 0


def test_service_filter_keeps_remote_services_without_city_match(marketplace):
    api, _ = marketplace
    onsite = make_listing(api, template="service", city_id="ekb", service_mode="local")
    remote = make_listing(api, template="service", city_id=None, service_mode="remote")
    publish(api, onsite)
    publish(api, remote)
    results = api.list_listings(city_id="moscow", template="service")
    assert [row["id"] for row in results] == [remote["id"]]


def test_image_cleanup_candidates_have_no_embedded_ttl(marketplace):
    api, _ = marketplace
    pending = api.add_uploaded_image("alice", "objects/alice/orphan", "image/png", 100, None, None)
    candidates = api.list_unattached_uploads(datetime.now(timezone.utc), limit=10)
    assert [row["id"] for row in candidates] == [pending["id"]]


def test_database_triggers_enforce_two_members_and_monotonic_sequences(marketplace):
    api, store = marketplace
    listing = publish(api, make_listing(api))
    conversation = api.open_listing_conversation("bob", listing["id"])
    with pytest.raises(sa.exc.IntegrityError):
        with store.engine.begin() as db:
            db.execute(api.t["conversation_members"].insert().values(
                conversation_id=conversation["id"], user_id="mallory", last_read_seq=0))
    message = api.send_message("bob", conversation["id"], "client-1", "test")
    assert message["seq"] == 1
    api.mark_read("alice", conversation["id"], 1)
    with pytest.raises(sa.exc.IntegrityError):
        with store.engine.begin() as db:
            db.execute(api.t["conversation_members"].update().where(
                api.t["conversation_members"].c.conversation_id == conversation["id"],
                api.t["conversation_members"].c.user_id == "alice").values(last_read_seq=0))
    with pytest.raises(sa.exc.IntegrityError):
        with store.engine.begin() as db:
            db.execute(api.t["conversation_messages"].insert().values(
                id="bad-seq", conversation_id=conversation["id"], seq=3, sender_id=None,
                kind="system", text=None, payload={"event_type": "bad"},
                client_message_id=None, fingerprint=None))


def test_publish_and_photo_delete_race_never_publishes_without_photo(marketplace):
    api, _ = marketplace
    listing = make_listing(api)
    image = add_photo(api, listing_id=listing["id"])
    revision = api.get_listing("alice", listing["id"])["revision"]
    gate = Barrier(2)

    def do_publish():
        gate.wait()
        try:
            return api.publish_listing("alice", listing["id"], revision)["status"]
        except StorageError as exc:
            return exc.code

    def do_delete():
        gate.wait()
        try:
            api.delete_image("alice", image["id"])
            return "deleted"
        except StorageError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = [pool.submit(do_publish), pool.submit(do_delete)]
        result = [future.result() for future in outcomes]
    image_row = api.t["listing_images"]
    with api.store.engine.connect() as db:
        state = db.execute(sa.select(image_row.c.state, image_row.c.listing_id).where(
            image_row.c.id == image["id"])).one()
        status = db.execute(sa.select(api.t["listings"].c.status).where(
            api.t["listings"].c.id == listing["id"])).scalar_one()
    if status == "published":
        assert state.state == "ready" and state.listing_id == listing["id"]
    else:
        assert status == "draft" and state.state == "deleted" and state.listing_id is None
        assert "REVISION_CONFLICT" in result
        api.delete_image("alice", image["id"])
        with api.store.engine.connect() as db:
            cleanup_events = db.execute(sa.select(sa.func.count()).select_from(api.t["outbox_events"])
                .where(api.t["outbox_events"].c.aggregate_id == image["id"])).scalar_one()
        assert cleanup_events == 1


def test_legacy_deals_reuse_one_conversation_and_allow_many_deals(marketplace):
    from datetime import datetime, timezone
    api, store = marketplace
    deals = api.t["deals"]
    with store.transaction() as db:
        for deal_id in ("legacy-1", "legacy-2"):
            db.execute(deals.insert().values(id=deal_id, creator_id="alice", recipient_id="bob",
                version=1, status="sent", sent_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc)))
    first = api.open_deal_conversation("alice", "legacy-1")
    second = api.open_deal_conversation("bob", "legacy-2")
    assert first["id"] == second["id"] and second["listing_id"] is None
    with store.engine.connect() as db:
        count = db.execute(sa.select(sa.func.count()).select_from(api.t["conversation_deals"])
            .where(api.t["conversation_deals"].c.conversation_id == first["id"])).scalar_one()
    assert count == 2


def test_0005_downgrade_refuses_to_delete_marketplace_data(marketplace, database_url):
    from alembic import command
    from alembic.config import Config
    from conftest import ROOT
    api, _ = marketplace
    listing = publish(api, make_listing(api))
    conversation = api.open_listing_conversation("bob", listing["id"])
    config = Config(str(ROOT / "alembic.ini"))
    config.attributes["database_url"] = database_url
    with api.store.engine.connect() as db:
        before_revision = db.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one()
    with pytest.raises(RuntimeError, match="contains data"):
        command.downgrade(config, "0004")
    with api.store.engine.connect() as db:
        # PostgreSQL rolls back 0006 -> 0005 too when the following downgrade refuses data loss.
        expected = before_revision if api.store.engine.dialect.name == "postgresql" else "0005"
        assert db.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one() == expected
    with pytest.raises(sa.exc.IntegrityError):
        with api.store.engine.begin() as db:
            db.execute(api.t["conversation_members"].insert().values(
                conversation_id=conversation["id"], user_id="mallory", last_read_seq=0))
