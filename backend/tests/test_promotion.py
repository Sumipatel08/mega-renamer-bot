from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from telegram.ext import CallbackQueryHandler

from megabot import manager_service as ms, promotion, temporary_mail
from megabot.bot import MegaRenamerBot, build_application
from megabot.client import Node, Tree
from megabot.inbox import Inbox
from megabot.manager import Manager
from test_credentials import callback
from test_manager import update
from test_megabot_handlers import OWNER, run

URL = 'https://mega.nz/folder/ABCDEFGH#key'
FILE_URL = 'https://mega.nz/file/ABCDEFGH#key'


async def save_promo(manager):
    req, _ = update()
    await Inbox(manager).save(req, 'promo.txt', b'synthetic promo', 'text')
    return await Inbox(manager).items.find_one({'user_id': manager.user_id})


def test_select_promo_from_private_inbox_and_disable_or_delete():
    async def check(store):
        await store.ensure_indexes()
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        try:
            doc = await save_promo(manager)
            event, ctx = callback(data=f"ib:f:{doc['_id']}")
            await manager.guard(manager.on_inbox_button)(event, ctx)
            assert (await manager.get_state())['promotion_item_id'] == doc['_id']
            req, ctx = update()
            await manager.guard(manager.cmd_promo)(req, ctx)
            assert 'promo.txt' in req.effective_chat.send_message.await_args.args[0]
            req, ctx = update(args=['My', 'Promo'])
            await manager.guard(manager.cmd_promoname)(req, ctx)
            assert (await manager.get_state())['promotion_folder_name'] == 'My Promo'
            req, ctx = update(args=['off'])
            await manager.guard(manager.cmd_promo)(req, ctx)
            assert (await manager.get_state())['promotion_item_id'] is None
            await manager.set_state(promotion_item_id=doc['_id'])
            event, ctx = callback(data=f"ib:x:{doc['_id']}")
            await manager.guard(manager.on_inbox_button)(event, ctx)
            assert 'promo setting' in event.callback_query.edit_message_text.await_args.args[0]
            event.callback_query.data = f"ib:d:{doc['_id']}"
            await manager.guard(manager.on_inbox_button)(event, ctx)
            assert (await manager.get_state())['promotion_item_id'] is None
            assert await Inbox(manager).item(doc['_id']) is None
        finally:
            await bot.http.aclose()
    run(check)


def test_promo_selection_is_isolated_and_callback_registered():
    async def check(store):
        await store.ensure_indexes()
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        app = build_application('1234:synthetic', store, OWNER)
        try:
            doc = await save_promo(manager)
            other_id = OWNER + 1
            await store.update_user(other_id, authorized=True)
            other = Manager(bot, other_id)
            event, ctx = callback(user=other_id, data=f"ib:f:{doc['_id']}")
            await other.guard(other.on_inbox_button)(event, ctx)
            assert 'nahi mila' in event.callback_query.message.reply_text.await_args.args[0]
            assert not (await other.get_state()).get('promotion_item_id')
            assert any(isinstance(h, CallbackQueryHandler) and h.pattern and h.pattern.match(f"ib:f:{doc['_id']}") for h in app.handlers[0])
        finally:
            await bot.http.aclose()
            await app.post_shutdown(app)
    run(check)


def test_folder_job_adds_promo_after_rename_and_shares_complete_tree():
    async def check(store):
        from megabot.client import Node, Tree
        await store.ensure_indexes()
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        account = {'id': 'one', 'label': 'One', 'email': 'one@example.invalid'}
        events = []
        tree = Tree(root='drive')
        tree.add(Node('copy', 'drive', 1, 'Movie', {'n': 'Movie'}, [], []))
        tree.add(Node('file', 'copy', 0, 'Old.mkv', {'n': 'Old.mkv'}, [], []))
        async def rename(items):
            events.append('rename')
            assert {name for _, name in items} == {'Channel', 'Channel.mkv'}
            return items, 0
        client = SimpleNamespace(fetch_tree=AsyncMock(return_value=tree), rename_many=AsyncMock(side_effect=rename))
        async def operation(acc, fn, *args):
            if fn == ms.public_folder_nodes:
                return [{'h': 'copy', 't': 1}, {'h': 'file', 't': 0}]
            if fn == ms.import_folder_link:
                events.append('copy')
                return 'copy'
            if fn == ms.mkdir:
                events.append('mkdir')
                assert args == ('Promotional', 'copy')
                return 'promo-folder'
            raise AssertionError(fn)
        async def upload(c, content, name, dest):
            events.append('upload')
            assert c is client and content == b'synthetic promo' and name == 'promo.txt' and dest == 'promo-folder'
            return 'promo-file'
        async def share(acc, handle, *, expected_count=None):
            events.append('share')
            assert handle == 'copy' and expected_count == 4
            return 'https://mega.nz/folder/NEW#key'
        try:
            doc = await save_promo(manager)
            await manager.set_state(promotion_item_id=doc['_id'])
            req, _ = update()
            with patch.object(manager, 'run', new=operation), patch.object(manager, 'account_client', new=AsyncMock(return_value=client)), \
                    patch.object(manager, 'refresh_storage', new=AsyncMock(return_value={'used': 0, 'total': 999})), \
                    patch.object(manager, 'get_share_link', new=share), patch.object(promotion, 'upload_bytes', new=upload), \
                    patch.object(ms, 'folder_info', return_value={'name': 'Movie', 'size': 10, 'files': 1, 'folders': 1}):
                assert await manager.save_link(req, URL, account=account, job_prefix='Channel', job_scope='all', job_keep_old=False)
            assert events == ['copy', 'rename', 'mkdir', 'upload', 'share']
            assert 'Promo file add' in req.message.reply_text.return_value.edit_text.await_args.args[0]
            assert (await Inbox(manager).item(doc['_id']))['upload_state'] == 'saved'
            assert (await manager.get_state())['last_import'] == {'account_id': 'one', 'handle': 'copy'}
        finally:
            await bot.http.aclose()
    run(check)


def test_file_link_reuses_existing_promo_folder_beside_file():
    async def check(store):
        await store.ensure_indexes()
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        account = {'id': 'one', 'label': 'One', 'email': 'one@example.invalid'}
        tree = Tree(root='drive')
        tree.add(Node('promoh', 'drive', 1, 'Promotional', {'n': 'Promotional'}, [], []))
        client = SimpleNamespace(fetch_tree=AsyncMock(return_value=tree))
        async def operation(acc, fn, *args):
            if fn == ms.link_info:
                return {'name': 'video.mkv', 'size': 3}
            if fn == ms.import_link:
                return 'copyfile'
            raise AssertionError('mkdir should not be called')
        try:
            doc = await save_promo(manager)
            await manager.set_state(promotion_item_id=doc['_id'], last_import={'account_id': 'one', 'handle': 'old-folder'})
            req, _ = update()
            with patch.object(manager, 'run', new=operation), patch.object(manager, 'account_client', new=AsyncMock(return_value=client)), \
                    patch.object(manager, 'refresh_storage', new=AsyncMock(return_value={'used': 0, 'total': 999})), \
                    patch.object(manager, 'get_share_link', new=AsyncMock(return_value='https://mega.nz/file/new#key')) as share, \
                    patch.object(promotion, 'upload_bytes', new=AsyncMock(return_value='promo-file')) as upload:
                assert await manager.save_link(req, FILE_URL, account=account)
                upload.assert_awaited_once_with(client, b'synthetic promo', 'promo.txt', 'promoh')
                share.assert_awaited_once_with(account, 'copyfile')
            assert 'bagal' in req.message.reply_text.return_value.edit_text.await_args.args[0]
            assert (await manager.get_state())['last_import'] is None
        finally:
            await bot.http.aclose()
    run(check)


def test_existing_promo_in_import_counts_only_uploaded_file():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        account = {'id': 'one', 'email': 'own@example.invalid'}
        tree = Tree(root='drive')
        tree.add(Node('copy', 'drive', 1, 'Movie', {'n': 'Movie'}, [], []))
        tree.add(Node('existing', 'copy', 1, 'My Promo', {'n': 'My Promo'}, [], []))
        client = SimpleNamespace(fetch_tree=AsyncMock(return_value=tree))
        try:
            with patch.object(manager, 'account_client', new=AsyncMock(return_value=client)), \
                    patch.object(manager, 'run', new=AsyncMock()) as mkdir, \
                    patch.object(promotion, 'upload_bytes', new=AsyncMock(return_value='file')) as upload:
                added = await promotion.add_to_import(manager, account, 'copy', True,
                    {'name': 'p.txt', 'content': b'promo', 'folder_name': 'My Promo'})
                assert added == 1
                mkdir.assert_not_awaited()
                upload.assert_awaited_once_with(client, b'promo', 'p.txt', 'existing')
                tree.add(Node('other', 'copy', 1, 'My Promo', {'n': 'My Promo'}, [], []))
                with pytest.raises(promotion.PromotionError):
                    await promotion.add_to_import(manager, account, 'copy', True,
                        {'name': 'p.txt', 'content': b'promo', 'folder_name': 'My Promo'})
                assert upload.await_count == 1
        finally:
            await bot.http.aclose()
    run(check)


def test_missing_promo_stops_before_copy_and_uncertain_promo_never_retries():
    async def check(store):
        await store.ensure_indexes()
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        account = {'id': 'one', 'label': 'One', 'email': 'one@example.invalid'}
        try:
            await manager.set_state(promotion_item_id='0' * 32)
            req, _ = update()
            with patch.object(manager, 'run', new=AsyncMock()) as operation:
                assert not await manager.save_link(req, URL, account=account)
                operation.assert_not_awaited()
            assert 'copy shuru nahi' in req.message.reply_text.return_value.edit_text.await_args.args[0]
            doc = await save_promo(manager)
            await manager.set_state(promotion_item_id=doc['_id'])
            tree = Tree(root='drive')
            tree.add(Node('copy', 'drive', 1, 'Movie', {'n': 'Movie'}, [], []))
            client = SimpleNamespace(fetch_tree=AsyncMock(return_value=tree))
            async def operation(acc, fn, *args):
                if fn == ms.public_folder_nodes:
                    return [{'h': 'copy', 't': 1}]
                if fn == ms.import_folder_link:
                    return 'copy'
                if fn == ms.mkdir:
                    return 'promo-folder'
                raise AssertionError(fn)
            req, _ = update()
            with patch.object(manager, 'run', new=operation), patch.object(manager, 'account_client', new=AsyncMock(return_value=client)), \
                    patch.object(manager, 'refresh_storage', new=AsyncMock(return_value={'used': 0, 'total': 999})), \
                    patch.object(manager, 'get_share_link', new=AsyncMock()) as share, \
                    patch.object(promotion, 'upload_bytes', new=AsyncMock(side_effect=TimeoutError())) as upload, \
                    patch.object(ms, 'folder_info', return_value={'name': 'Movie', 'size': 1, 'files': 0, 'folders': 1}):
                assert not await manager.save_link(req, URL, account=account)
                upload.assert_awaited_once()
                share.assert_not_awaited()
            assert 'copy ho gayi' in req.message.reply_text.return_value.edit_text.await_args.args[0]
        finally:
            await bot.http.aclose()
    run(check)


def test_auto_account_flow_adds_promo_to_new_account():
    async def check(store):
        await store.ensure_indexes()
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        tree = Tree(root='drive')
        tree.add(Node('copy', 'drive', 1, 'Movie', {'n': 'Movie'}, [], []))
        client = SimpleNamespace(fetch_tree=AsyncMock(return_value=tree))
        session = SimpleNamespace(sid='new', master_key=[1, 2, 3, 4], user_handle='u')
        events = []
        async def authenticate(uid, args, save):
            await save(args[0], session)
            return client
        async def operation(acc, fn, *args):
            assert acc['email'] == 'new@example.invalid'
            if fn == ms.public_folder_nodes:
                return [{'h': 'copy', 't': 1}]
            if fn == ms.import_folder_link:
                return 'copy'
            if fn == ms.mkdir:
                events.append('folder')
                return 'promo-folder'
            raise AssertionError(fn)
        try:
            doc = await save_promo(manager)
            await manager.set_state(promotion_item_id=doc['_id'])
            req, _ = update(message_text=URL)
            with patch.object(temporary_mail, 'create_inbox', new=AsyncMock(return_value=temporary_mail.Inbox('new@example.invalid', 'token', 'a' * 24))), \
                    patch.object(temporary_mail, 'wait_for_confirmation', new=AsyncMock(return_value='code')), \
                    patch.object(ms, 'begin_signup', new=AsyncMock()), patch.object(ms, 'confirm_signup', new=AsyncMock()), \
                    patch.object(ms, 'ensure_signup_keys', new=AsyncMock()), patch.object(bot, 'authenticate', new=authenticate), \
                    patch.object(manager, 'run', new=operation), patch.object(manager, 'account_client', new=AsyncMock(return_value=client)), \
                    patch.object(manager, 'refresh_storage', new=AsyncMock(return_value={'used': 0, 'total': 999})), \
                    patch.object(manager, 'get_share_link', new=AsyncMock(return_value='https://mega.nz/folder/NEW#key')) as share, \
                    patch.object(promotion, 'upload_bytes', new=AsyncMock(return_value='promofile')) as upload, \
                    patch.object(ms, 'folder_info', return_value={'name': 'Movie', 'size': 1, 'files': 0, 'folders': 1}):
                assert await manager.auto_folder(req, URL, None, {'root': False, 'folders': False, 'files': False})
                upload.assert_awaited_once_with(client, b'synthetic promo', 'promo.txt', 'promo-folder')
                assert share.await_args.kwargs['expected_count'] == 3
                assert share.await_args.args[0]['email'] == 'new@example.invalid'
            assert events == ['folder']
        finally:
            await bot.http.aclose()
    run(check)
