from datetime import datetime, timedelta, timezone

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config

from backend.marketplace_storage import StorageError
from backend.storage import DRAFT_REFRESH
from conftest import ROOT
from test_marketplace_storage import marketplace, make_listing, publish


def test_own_outgoing_message_is_not_unread(marketplace):
    api,_=marketplace
    listing=publish(api,make_listing(api))
    c=api.open_listing_conversation('bob',listing['id'])
    api.send_message('bob',c['id'],'my-message','Здравствуйте')
    assert api.list_conversations('bob')[0]['unread'] is False

def test_published_listing_can_be_edited_for_current_ui(marketplace):
    api,_=marketplace
    listing=publish(api,make_listing(api))
    draft=api.reopen_listing('alice',listing['id'],listing['revision'])
    edited=api.update_draft('alice',draft['id'],draft['revision'],{'title':'Новое название'})
    result=api.publish_listing('alice',edited['id'],edited['revision'])
    assert result['status']=='published' and result['title']=='Новое название'

def test_deal_from_listing_keeps_original_conversation(marketplace):
    api,store=marketplace
    listing=publish(api,make_listing(api))
    c=api.open_listing_conversation('bob',listing['id'])
    with store.transaction() as db:
        db.execute(api.t['deals'].insert().values(id='from-listing',creator_id='bob',recipient_id='alice',version=1,status='draft',updated_at=datetime.now(timezone.utc)))
    api.link_conversation_deal('bob',c['id'],'from-listing')
    opened=api.open_deal_conversation('bob','from-listing')
    assert opened['id']==c['id']

def test_listing_zero_price_is_rejected_at_publication(marketplace):
    api,_=marketplace
    listing=make_listing(api)
    listing=api.update_draft('alice',listing['id'],listing['revision'],{'amount_minor':0})
    with pytest.raises(StorageError):
        publish(api,listing)


def _chat(api):
    listing = make_listing(api)
    api.publish_listing("alice", listing["id"], listing["revision"])
    return api.open_listing_conversation("bob", listing["id"])["id"]


def _deal(api, deal_id):
    with api.store.transaction() as db:
        db.execute(api.t["deals"].insert().values(
            id=deal_id, creator_id="bob", recipient_id="alice", version=1,
            status="draft", updated_at=datetime.now(timezone.utc)))


def test_one_source_chat_and_private_draft(marketplace):
    api, store = marketplace
    first, other = _chat(api), _chat(api)
    _deal(api, "draft")
    for actor in ("mallory", "alice"):
        with pytest.raises(StorageError, match="DEAL_NOT_FOUND"):
            api.link_conversation_deal(actor, first, "draft")
    api.link_conversation_deal("bob", first, "draft")
    api.link_conversation_deal("bob", first, "draft")
    with pytest.raises(StorageError, match="DEAL_CONVERSATION_CONFLICT"):
        api.link_conversation_deal("bob", other, "draft")
    with pytest.raises(sa.exc.IntegrityError), store.transaction() as db:
        db.execute(api.t["conversation_deals"].insert().values(conversation_id=other, deal_id="draft"))
    for actor in ("alice", "mallory"):
        with pytest.raises(StorageError, match="DEAL_NOT_FOUND"):
            api.open_deal_conversation(actor, "draft")
    deals = api.t["deals"]
    with store.transaction() as db:
        db.execute(deals.update().values(sent_at=datetime.now(timezone.utc), status="sent"))
    assert api.open_deal_conversation("alice", "draft")["id"] == first
    with store.transaction() as db:
        db.execute(deals.update().values(recipient_id="mallory"))
    for actor in ("alice", "bob", "mallory"):
        with pytest.raises(StorageError, match="DEAL_NOT_FOUND"):
            api.open_deal_conversation(actor, "draft")


def test_outgoing_preserves_unread_incoming_and_system(marketplace):
    api, _ = marketplace
    chat = _chat(api)
    api.send_message("alice", chat, "one", "Привет")
    api.send_message("bob", chat, "two", "Здравствуйте")
    api.add_system_event(chat, "deal.sent", {})
    assert api.list_conversations("bob")[0]["unread_count"] == 2
    api.mark_read("bob", chat, 3)
    assert api.list_conversations("bob")[0]["unread_count"] == 0


def test_pending_photo_prevents_publication(marketplace):
    api, _ = marketplace
    listing = make_listing(api)["id"]
    api.add_uploaded_image("alice", "pending", "image/jpeg", 500, None, None,
                           listing_id=listing, position=0)
    with pytest.raises(StorageError, match="LISTING_IMAGES_REQUIRED"):
        api.publish_listing("alice", listing, api.get_listing("alice", listing)["revision"])


def _config(url):
    config = Config(str(ROOT / "alembic.ini"))
    config.attributes["database_url"] = url
    return config


def test_refresh_history_and_scoped_keys(marketplace, database_url):
    api, store = marketplace
    chat = _chat(api)
    context, preview = DRAFT_REFRESH["context"], DRAFT_REFRESH["preview"]
    now = datetime.now(timezone.utc)
    for deal_id in ("a", "b"):
        _deal(api, deal_id)
        with store.transaction() as db:
            db.execute(context.insert().values(deal_id=deal_id, owner_id="bob", conversation_id=chat,
                       baseline={"seq": 1}, analyzed={"seq": 2}, applied={"seq": 3}, dismissed={"seq": 4}))
            values = dict(deal_id=deal_id, idempotency_key="same", request_hash="a"*64,
                          base_revision=1, status="pending", snapshot={"seq": 2},
                          created_at=now, expires_at=now + timedelta(hours=1))
            db.execute(preview.insert().values(id=deal_id, **values))
    with pytest.raises(sa.exc.IntegrityError), store.transaction() as db:
        db.execute(preview.insert().values(id="duplicate", **values))
    for invalid in (dict(status="unknown"), dict(base_revision=0)):
        with pytest.raises(sa.exc.IntegrityError), store.transaction() as db:
            db.execute(preview.update().values(**invalid))
    with pytest.raises(RuntimeError, match="populated draft"):
        command.downgrade(_config(database_url), "0005")
    store.initialize()
    with store.transaction() as db:
        db.execute(api.t["deals"].delete().where(api.t["deals"].c.id == "a"))
        assert db.scalars(sa.select(preview.c.deal_id)).all() == ["b"]
        row = db.execute(sa.select(context)).mappings().one()
        assert row["deal_id"] == "b"
        assert [row[k]["seq"] for k in ("baseline", "analyzed", "applied", "dismissed")] == [1, 2, 3, 4]


def test_upgrade_from_0004_preserves_data_and_rejects_ambiguous_links(marketplace, database_url):
    api, store = marketplace
    cfg = _config(database_url)
    command.downgrade(cfg, "0004")
    _deal(api, "legacy")
    command.upgrade(cfg, "0005")
    first, second = _chat(api), _chat(api)
    links = api.t["conversation_deals"]
    with store.transaction() as db:
        db.execute(links.insert(), [{"conversation_id": c, "deal_id": "legacy"} for c in (first, second)])
    with pytest.raises(RuntimeError, match="multiple conversations"):
        command.upgrade(cfg, "0006")
    with store.transaction() as db:
        assert set(db.scalars(sa.select(links.c.conversation_id))) == {first, second}
        assert not sa.inspect(db.connection()).has_table("draft_context_states")
        db.execute(links.delete().where(links.c.conversation_id == second))
    command.upgrade(cfg, "head")
    store.initialize()
    assert api.open_deal_conversation("bob", "legacy")["id"] == first
