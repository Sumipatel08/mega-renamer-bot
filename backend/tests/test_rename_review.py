import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from cryptography.fernet import Fernet
from telegram import Update
from telegram.ext import CallbackQueryHandler

from megabot.bot import MegaRenamerBot, build_application
from megabot.client import Node, Tree
from megabot.manager import Manager
from megabot.rename_review import RenameReview
from megabot.store import Store
from test_credentials import callback
from test_manager import update
from test_megabot_handlers import OWNER, run


def tree_fixture():
    tree = Tree(root='root')
    tree.add(Node('one', 'root', 0, 'Movie.mkv', {'n': 'Movie.mkv'}, [], []))
    tree.add(Node('two', 'root', 0, 'Other.mp4', {'n': 'Other.mp4'}, [], []))
    return tree


async def prepared(store, bot, client):
    session = SimpleNamespace(sid='synthetic-session', master_key=[1, 2, 3, 4], user_handle='synthetic-handle')
    await store.save_session(OWNER, 'test@example.invalid', session)
    await store.update_user(OWNER, prefix='Channel')
    req, ctx = update()
    req.effective_user.username, req.effective_user.first_name = 'tester', 'Test'
    msg = SimpleNamespace(edit_text=AsyncMock())
    with patch.object(bot, 'send', new=AsyncMock(return_value=msg)):
        await bot.run_rename(req, ctx, await bot.user(req), req.effective_user, get_client=AsyncMock(return_value=client))
    return await store.db.rename_reviews.find_one({'user_id': OWNER}), msg


def test_preview_confirmation_and_undo_restore_original_names_after_restart():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        tree = tree_fixture()
        async def rename(items, on_progress=None):
            for node, name in items:
                node.name = name
            return items, 0
        client = SimpleNamespace(user_handle='synthetic-handle', fetch_tree=AsyncMock(return_value=tree), rename_many=AsyncMock(side_effect=rename))
        try:
            doc, msg = await prepared(store, bot, client)
            assert doc['state'] == 'preview'
            client.rename_many.assert_not_awaited()
            assert 'Movie.mkv' in msg.edit_text.await_args.args[0]
            raw = await store.db.rename_review_blobs.chunks.find_one({'files_id': doc['blob']})
            assert b'Movie.mkv' not in bytes(raw['data'])
            event, ctx = callback(data=f"rp:c:{doc['_id']}")
            event.effective_user.username, event.effective_user.first_name = 'tester', 'Test'
            with patch.object(RenameReview, 'resolve', new=AsyncMock(return_value=client)):
                await RenameReview(bot).button(event, ctx)
                await RenameReview(bot).button(event, ctx)
            assert client.rename_many.await_count == 1
            assert tree.nodes['one'].name == 'Channel.mkv'
            assert (await store.db.rename_reviews.find_one({'_id': doc['_id']}))['state'] == 'done'
            assert (await store.stats())['renamed'] == 2
            bot2 = MegaRenamerBot(store, OWNER)
            try:
                req, ctx = update()
                bot2.send = AsyncMock()
                await RenameReview(bot2).last_undo(req, ctx)
                assert 'Undo preview' in bot2.send.await_args.args[1]
                event, ctx = callback(data=f"rp:u:{doc['_id']}")
                event.effective_user.username, event.effective_user.first_name = 'tester', 'Test'
                with patch.object(RenameReview, 'resolve', new=AsyncMock(return_value=client)):
                    await RenameReview(bot2).button(event, ctx)
                assert tree.nodes['one'].name == 'Movie.mkv' and tree.nodes['two'].name == 'Other.mp4'
                assert (await store.db.rename_reviews.find_one({'_id': doc['_id']}))['state'] == 'undone'
            finally:
                await bot2.http.aclose()
        finally:
            await bot.http.aclose()
    run(check)


def test_stale_cancel_expiry_and_foreign_user_do_not_write():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        tree = tree_fixture()
        client = SimpleNamespace(user_handle='synthetic-handle', fetch_tree=AsyncMock(return_value=tree), rename_many=AsyncMock())
        try:
            doc, _ = await prepared(store, bot, client)
            foreign, ctx = callback(user=OWNER+1, data=f"rp:c:{doc['_id']}")
            await store.update_user(OWNER+1, authorized=True)
            await RenameReview(bot).button(foreign, ctx)
            client.rename_many.assert_not_awaited()
            tree.nodes['one'].name = 'changed elsewhere.mkv'
            event, ctx = callback(data=f"rp:c:{doc['_id']}")
            with patch.object(RenameReview, 'resolve', new=AsyncMock(return_value=client)):
                await RenameReview(bot).button(event, ctx)
            assert 'preview ke baad' in event.effective_chat.send_message.await_args.args[0]
            client.rename_many.assert_not_awaited()
            await store.db.rename_reviews.update_one({'_id': doc['_id']}, {'$set': {'expires_at': time.time()-1}})
            await RenameReview(bot).button(event, ctx)
            assert event.callback_query.answer.await_args.kwargs['show_alert']
            doc, _ = await prepared(store, bot, client)
            event, ctx = callback(data=f"rp:x:{doc['_id']}")
            await RenameReview(bot).button(event, ctx)
            assert (await store.db.rename_reviews.find_one({'_id': doc['_id']}))['state'] == 'cancelled'
        finally:
            await bot.http.aclose()
    run(check)


def test_uncertain_partial_undo_skips_changed_and_conflicting_files():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        tree = tree_fixture()
        async def ambiguous(items, on_progress=None):
            items[0][0].name = items[0][1]
            raise TimeoutError()
        client = SimpleNamespace(user_handle='synthetic-handle', fetch_tree=AsyncMock(return_value=tree), rename_many=AsyncMock(side_effect=ambiguous))
        try:
            doc, _ = await prepared(store, bot, client)
            event, ctx = callback(data=f"rp:c:{doc['_id']}")
            with patch.object(RenameReview, 'resolve', new=AsyncMock(return_value=client)):
                await RenameReview(bot).button(event, ctx)
            assert (await store.db.rename_reviews.find_one({'_id': doc['_id']}))['state'] == 'uncertain'
            assert client.rename_many.await_count == 1
            tree.add(Node('foreign', 'root', 0, 'Movie.mkv', {'n':'Movie.mkv'}, [], []))
            event, ctx = callback(data=f"rp:u:{doc['_id']}")
            with patch.object(RenameReview, 'resolve', new=AsyncMock(return_value=client)):
                await RenameReview(bot).button(event, ctx)
            assert client.rename_many.await_count == 1
            assert 'matching items nahi' in event.effective_chat.send_message.await_args.args[0]
            tree.nodes.pop('foreign')
            async def restore(items, on_progress=None):
                for node, name in items:
                    node.name = name
                return items, 0
            client.rename_many.side_effect = restore
            with patch.object(RenameReview, 'resolve', new=AsyncMock(return_value=client)):
                await RenameReview(bot).button(event, ctx)
            assert tree.nodes['one'].name == 'Movie.mkv'
        finally:
            await bot.http.aclose()
    run(check)


def test_session_identity_must_match_and_routes_are_unique():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        app = build_application('1234:synthetic', store, OWNER)
        client = SimpleNamespace(user_handle='synthetic-handle', fetch_tree=AsyncMock(return_value=tree_fixture()))
        try:
            doc, _ = await prepared(store, bot, client)
            session = SimpleNamespace(sid='other', master_key=[1,2,3,4], user_handle='different')
            await store.save_session(OWNER, 'test@example.invalid', session)
            with pytest.raises(ValueError, match='identity changed'):
                await RenameReview(bot).resolve(doc)
            for action in ('c', 'u', 'x', 'd', 'e'):
                data = f"rp:{action}:{doc['_id']}"
                event = Update.de_json({'update_id': 1, 'callback_query': {'id': 'x', 'chat_instance': 'x', 'data': data, 'from': {'id': OWNER, 'is_bot': False, 'first_name': 'X'}, 'message': {'message_id': 1, 'date': 1, 'chat': {'id': OWNER, 'type': 'private'}}}}, app.bot)
                assert len([h for h in app.handlers[0] if isinstance(h, CallbackQueryHandler) and h.check_update(event)]) == 1
        finally:
            await bot.http.aclose()
            await app.post_shutdown(app)
    run(check)


def test_managed_account_preview_uses_original_account_after_selection_changes():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        uid = OWNER + 1
        await store.update_user(uid, authorized=True, prefix='Channel')
        manager = Manager(bot, uid)
        bot.managers[uid] = manager
        session = SimpleNamespace(sid='managed-session', master_key=[1, 2, 3, 4], user_handle='managed-handle')
        account = {'id': 'one', 'email': 'member@example.invalid', 'session': store.encode_session(session)}
        await manager.db.mega_accounts.insert_one(account)
        client = SimpleNamespace(user_handle='managed-handle', fetch_tree=AsyncMock(return_value=tree_fixture()))
        req, ctx = update(owner=uid)
        try:
            with patch.object(bot, 'send', new=AsyncMock(return_value=SimpleNamespace(edit_text=AsyncMock()))):
                await bot.run_rename(req, ctx, await bot.user(req), req.effective_user,
                                     get_client=AsyncMock(return_value=client), managed_account=account)
            doc = await store.db.rename_reviews.find_one({'user_id': uid})
            await manager.set_state(active_account_id='another')
            resolved = await RenameReview(bot).resolve(doc)
            assert resolved.sid == 'managed-session' and resolved.user_handle == 'managed-handle'
            await manager.db.mega_accounts.delete_one({'id': 'one'})
            with pytest.raises(ValueError, match='unavailable'):
                await RenameReview(bot).resolve(doc)
        finally:
            await bot.http.aclose()
    run(check)


def test_partial_rename_undo_only_restores_completed_items():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        tree = tree_fixture()
        async def partial(items, on_progress=None):
            items[0][0].name = items[0][1]
            return items[:1], 1
        client = SimpleNamespace(user_handle='synthetic-handle', fetch_tree=AsyncMock(return_value=tree), rename_many=AsyncMock(side_effect=partial))
        try:
            doc, _ = await prepared(store, bot, client)
            event, ctx = callback(data=f"rp:c:{doc['_id']}")
            event.effective_user.username, event.effective_user.first_name = 'tester', 'Test'
            with patch.object(RenameReview, 'resolve', new=AsyncMock(return_value=client)):
                await RenameReview(bot).button(event, ctx)
            assert (await store.db.rename_reviews.find_one({'_id': doc['_id']}))['state'] == 'partial'
            async def restore(items, on_progress=None):
                assert [node.h for node, _ in items] == ['one']
                for node, name in items:
                    node.name = name
                return items, 0
            client.rename_many.side_effect = restore
            event, ctx = callback(data=f"rp:u:{doc['_id']}")
            with patch.object(RenameReview, 'resolve', new=AsyncMock(return_value=client)):
                await RenameReview(bot).button(event, ctx)
            assert tree.nodes['one'].name == 'Movie.mkv' and tree.nodes['two'].name == 'Other.mp4'
        finally:
            await bot.http.aclose()
    run(check)


def test_last_undo_uses_execution_order_not_preview_creation_order():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        client = SimpleNamespace(user_handle='synthetic-handle', fetch_tree=AsyncMock(return_value=tree_fixture()))
        try:
            first, _ = await prepared(store, bot, client)
            second, _ = await prepared(store, bot, client)
            await store.db.rename_reviews.update_one({'_id': first['_id']}, {'$set': {'state': 'done', 'action_at': '2026-01-02'}})
            await store.db.rename_reviews.update_one({'_id': second['_id']}, {'$set': {'state': 'done', 'action_at': '2026-01-01'}})
            req, ctx = update()
            bot.send = AsyncMock()
            await RenameReview(bot).last_undo(req, ctx)
            markup = bot.send.await_args.kwargs['reply_markup']
            assert markup.inline_keyboard[0][0].callback_data == f"rp:u:{first['_id']}"
        finally:
            await bot.http.aclose()
    run(check)


def test_preview_expiring_during_recheck_never_writes():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        tree = tree_fixture()
        client = SimpleNamespace(user_handle='synthetic-handle', fetch_tree=AsyncMock(return_value=tree), rename_many=AsyncMock())
        try:
            doc, _ = await prepared(store, bot, client)
            async def expire():
                await store.db.rename_reviews.update_one({'_id': doc['_id']}, {'$set': {'expires_at': time.time() - 1}})
                return tree
            client.fetch_tree.side_effect = expire
            event, ctx = callback(data=f"rp:c:{doc['_id']}")
            with patch.object(RenameReview, 'resolve', new=AsyncMock(return_value=client)):
                await RenameReview(bot).button(event, ctx)
            client.rename_many.assert_not_awaited()
        finally:
            await bot.http.aclose()
    run(check)
