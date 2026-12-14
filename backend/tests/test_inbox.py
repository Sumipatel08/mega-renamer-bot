import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from Crypto.Cipher import AES
from Crypto.Util import Counter
from mega import Mega

from megabot.bot import MegaRenamerBot
from megabot.client import Tree
from megabot.crypto import a32_to_bytes, b64_to_a32, b64url_decode, decrypt_attr, decrypt_key
from megabot.inbox import Inbox, MAX_BYTES
from megabot.manager import Manager
from megabot.upload import UploadError, upload_bytes, upload_url
from test_credentials import callback
from test_manager import update
from test_megabot_handlers import OWNER, run


def test_text_and_forwarded_media_are_encrypted_persistent_and_private():
    async def check(store):
        await store.ensure_indexes()
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        try:
            req, ctx = update(message_text="Secret <message>")
            req.message.message_id = 1
            req.effective_chat.id = OWNER
            await manager.guard(manager.on_text)(req, ctx)
            item = await Inbox(manager).items.find_one({})
            assert item['name'] == 'message.txt' and await Inbox(manager).payload(item) == b'Secret <message>'
            blob = await store.db.inbox_blobs.chunks.find_one({"files_id": item['blob']})
            assert b'Secret <message>' not in bytes(blob['data'])
            other_id = OWNER + 1
            await store.update_user(other_id, authorized=True)
            other = Inbox(Manager(bot, other_id))
            assert await other.item(item['_id']) is None
            req, ctx = update()
            req.message.message_id = 2
            req.message.document = SimpleNamespace(file_id='telegram-file', file_name='photo.png', file_size=3)
            req.message.photo = []
            req.message.forward_origin = SimpleNamespace(type='user')
            req.effective_chat.id = OWNER
            ctx.bot = SimpleNamespace(get_file=AsyncMock(return_value=SimpleNamespace(file_size=3, download_as_bytearray=AsyncMock(return_value=bytearray(b'abc')))))
            await manager.guard(manager.on_media)(req, ctx)
            media = await Inbox(manager).items.find_one({'name': 'photo.png'})
            assert await Inbox(manager).payload(media) == b'abc'
            await manager.guard(manager.on_media)(req, ctx)
            assert await Inbox(manager).items.count_documents({'user_id': OWNER}) == 2
        finally:
            await bot.http.aclose()
    run(check)


def test_inbox_buttons_rename_open_delete_and_foreign_id():
    async def check(store):
        await store.ensure_indexes()
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        try:
            req, ctx = update(message_text='hello')
            await manager.guard(manager.on_text)(req, ctx)
            inbox = Inbox(manager)
            doc = await inbox.items.find_one({})
            event, ctx = callback(data=f"ib:r:{doc['_id']}")
            await manager.guard(manager.on_inbox_button)(event, ctx)
            rename, ctx = update(message_text='chosen.txt')
            await manager.guard(manager.on_text)(rename, ctx)
            doc = await inbox.item(doc['_id'])
            assert doc['name'] == 'chosen.txt'
            other_id = OWNER + 1
            await store.update_user(other_id, authorized=True)
            other = Manager(bot, other_id)
            event, ctx = callback(user=other_id, data=f"ib:v:{doc['_id']}")
            await other.guard(other.on_inbox_button)(event, ctx)
            assert 'nahi mila' in event.callback_query.message.reply_text.await_args.args[0]
            event, ctx = callback(data=f"ib:o:{doc['_id']}")
            event.callback_query.message.reply_document = AsyncMock()
            await manager.guard(manager.on_inbox_button)(event, ctx)
            assert event.callback_query.message.reply_document.await_args.kwargs['document'].getvalue() == b'hello'
            event, ctx = callback(data=f"ib:x:{doc['_id']}")
            await manager.guard(manager.on_inbox_button)(event, ctx)
            assert await inbox.item(doc['_id'])
            event.callback_query.data = f"ib:d:{doc['_id']}"
            await manager.guard(manager.on_inbox_button)(event, ctx)
            assert await inbox.item(doc['_id']) is None
        finally:
            await bot.http.aclose()
    run(check)


def test_auto_add_and_uncertain_upload_are_not_replayed():
    async def check(store):
        await store.ensure_indexes()
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        try:
            await store.db.mega_accounts.insert_one({'id': 'own', 'email': 'own@example.invalid', 'label': 'Own'})
            client = SimpleNamespace(fetch_tree=AsyncMock(return_value=Tree(root='root')))
            req, ctx = update(args=['on'])
            with patch.object(manager, 'account_client', new=AsyncMock(return_value=client)):
                await manager.guard(manager.cmd_inboxauto)(req, ctx)
            assert (await manager.get_state())['inbox_auto'] == {'account': 'own', 'folder': 'root'}
            incoming, ctx = update(message_text='hello')
            with patch.object(manager, 'account_client', new=AsyncMock(return_value=client)), \
                    patch('megabot.inbox.upload_bytes', new=AsyncMock(side_effect=RuntimeError('timeout'))) as upload:
                await manager.guard(manager.on_text)(incoming, ctx)
                doc = await Inbox(manager).items.find_one({})
                assert doc['upload_state'] == 'uncertain'
                await Inbox(manager).upload(incoming, doc)
                upload.assert_awaited_once()
            event, ctx = callback(data=f"ib:z:{doc['_id']}")
            await manager.guard(manager.on_inbox_button)(event, ctx)
            assert 'duplicate' in event.callback_query.edit_message_text.await_args.args[0]
            assert (await Inbox(manager).item(doc['_id']))['upload_state'] == 'uncertain'
            event.callback_query.data = f"ib:y:{doc['_id']}"
            await manager.guard(manager.on_inbox_button)(event, ctx)
            assert (await Inbox(manager).item(doc['_id']))['upload_state'] == 'saved'
            req, ctx = update(args=['off'])
            await manager.guard(manager.cmd_inboxauto)(req, ctx)
            assert (await manager.get_state())['inbox_auto'] is None
        finally:
            await bot.http.aclose()
    run(check)


def test_large_files_are_rejected_before_download():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        req, ctx = update()
        req.message.document = SimpleNamespace(file_id='big', file_name='big.bin', file_size=MAX_BYTES + 1)
        req.message.photo = []
        ctx.bot = SimpleNamespace(get_file=AsyncMock())
        try:
            await manager.guard(manager.on_media)(req, ctx)
            ctx.bot.get_file.assert_not_awaited()
            assert await Inbox(manager).items.count_documents({}) == 0
        finally:
            await bot.http.aclose()
    run(check)


def test_inbox_pagination_and_unapproved_media():
    async def check(store):
        await store.ensure_indexes()
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        try:
            req, ctx = update()
            inbox = Inbox(manager)
            for index in range(9):
                await inbox.save(req, f'file-{index}.txt', b'data', 'text')
            text, keyboard = await inbox.listing(0)
            assert '1/2' in text and any(b.callback_data == 'ib:p:1' for row in keyboard.inline_keyboard for b in row)
            text, keyboard = await inbox.listing(1)
            assert '2/2' in text and any(b.callback_data == 'ib:p:0' for row in keyboard.inline_keyboard for b in row)
            denied, ctx = update(owner=OWNER + 1)
            denied.message.document = SimpleNamespace(file_id='x', file_name='x.txt', file_size=1)
            ctx.bot = SimpleNamespace(get_file=AsyncMock())
            await manager.guard(manager.on_media)(denied, ctx)
            ctx.bot.get_file.assert_not_awaited()
            assert await inbox.items.count_documents({}) == 9
        finally:
            await bot.http.aclose()
    run(check)


def test_auto_upload_success_and_queued_inbox_text():
    async def check(store):
        await store.ensure_indexes()
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        try:
            await store.db.mega_accounts.insert_one({'id': 'own', 'email': 'own@example.invalid', 'label': 'Own'})
            client = SimpleNamespace(fetch_tree=AsyncMock(return_value=Tree(root='root')))
            await manager.set_state(inbox_auto={'account': 'own', 'folder': 'root'})
            await manager.lock.acquire()
            req, ctx = update(message_text='queued text')
            with patch.object(manager, 'account_client', new=AsyncMock(return_value=client)), \
                    patch('megabot.inbox.upload_bytes', new=AsyncMock(return_value='node')) as upload:
                task = asyncio.create_task(manager.guard(manager.on_text)(req, ctx))
                for _ in range(100):
                    if manager.auto_waiting:
                        break
                    await asyncio.sleep(0.01)
                assert manager.auto_waiting == 1
                manager.lock.release()
                await asyncio.wait_for(task, 3)
                upload.assert_awaited_once_with(client, b'queued text', 'message.txt', 'root')
            item = await Inbox(manager).items.find_one({})
            assert item['upload_state'] == 'uploaded' and item['mega_handle'] == 'node'
            assert manager.auto_waiting == 0
        finally:
            if manager.lock.locked():
                manager.lock.release()
            await bot.http.aclose()
    run(check)


@pytest.mark.parametrize('content', [b'', b'x', b'0123456789abcdef', b'x' * 1400000])
def test_mega_upload_encrypts_and_commits_once(content):
    async def check():
        master = [1, 2, 3, 4]
        writes, chunks = [], []
        async def request(commands):
            writes.extend(commands)
            if commands[0]['a'] == 'u':
                assert commands[0]['s'] == len(content)
                return [{'p': 'https://storage.mega.co.nz/upload'}]
            return [{'f': [{'h': 'newnode'}]}]
        async def post(url, *, content, timeout, follow_redirects):
            chunks.append(content)
            return httpx.Response(200, text='completionhandle')
        client = SimpleNamespace(request=request, master_key=master, req_id='id', http=SimpleNamespace(post=post))
        assert await upload_bytes(client, content, 'file.txt', 'destination') == 'newnode'
        assert [cmd['a'] for cmd in writes] == ['u', 'p']
        node = writes[1]['n'][0]
        file_key = decrypt_key(b64_to_a32(node['k']), master)
        key = [file_key[i] ^ file_key[i + 4] for i in range(4)]
        assert decrypt_attr(b64url_decode(node['a']), key)['n'] == 'file.txt'
        ctr = Counter.new(128, initial_value=((file_key[4] << 32) + file_key[5]) << 64)
        assert AES.new(a32_to_bytes(key), AES.MODE_CTR, counter=ctr).decrypt(b''.join(chunks)) == content
    asyncio.run(check())


def test_upload_rejects_untrusted_endpoint():
    for value in ('http://127.0.0.1/', 'https://mega.co.nz.attacker.invalid/x', 'https://user:pass@a.mega.nz/'):
        with pytest.raises(UploadError):
            upload_url(value)


def test_upload_error_is_not_retried_or_committed():
    async def check():
        request = AsyncMock(return_value=[{'p': 'https://storage.mega.co.nz/upload'}])
        post = AsyncMock(return_value=httpx.Response(503))
        client = SimpleNamespace(request=request, master_key=[1, 2, 3, 4], req_id='id', http=SimpleNamespace(post=post))
        with pytest.raises(UploadError):
            await upload_bytes(client, b'data', 'file.txt', 'destination')
        request.assert_awaited_once_with([{'a': 'u', 's': 4}])
        post.assert_awaited_once()
    asyncio.run(check())


@pytest.mark.parametrize('content', [b'', b'x', b'0123456789abcdef', b'x' * 1400000])
def test_upload_matches_pinned_mega_sdk_encryption(content, tmp_path):
    async def check():
        path = tmp_path / 'input.bin'
        path.write_bytes(content)
        keys = [11, 12, 13, 14, 15, 16]
        sdk_chunks, sdk_commands, our_chunks, our_commands = [], [], [], []
        sdk = Mega.__new__(Mega)
        sdk.master_key, sdk.request_id = (1, 2, 3, 4), 'id'
        def sdk_request(data):
            sdk_commands.append(data)
            return {'p': 'https://storage.mega.co.nz/upload'} if data['a'] == 'u' else {'f': [{'h': 'newnode'}]}
        sdk._api_request = sdk_request
        sdk._http = SimpleNamespace(post=lambda url, content: (sdk_chunks.append(content) or SimpleNamespace(text='completionhandle')))
        with patch('mega.mega.random.randint', side_effect=keys):
            sdk.upload(str(path), dest='destination', dest_filename='file.txt')

        async def request(commands):
            our_commands.extend(commands)
            return [{'p': 'https://storage.mega.co.nz/upload'}] if commands[0]['a'] == 'u' else [{'f': [{'h': 'newnode'}]}]
        async def post(url, *, content, timeout, follow_redirects):
            our_chunks.append(content)
            return httpx.Response(200, text='completionhandle')
        client = SimpleNamespace(request=request, master_key=[1, 2, 3, 4], req_id='id', http=SimpleNamespace(post=post))
        with patch('megabot.upload.secrets.randbits', side_effect=keys):
            await upload_bytes(client, content, 'file.txt', 'destination')
        assert our_chunks == sdk_chunks
        our_attr = our_commands[1]['n'][0].pop('a')
        sdk_attr = sdk_commands[1]['n'][0].pop('a')
        assert decrypt_attr(b64url_decode(our_attr), keys[:4]) == decrypt_attr(b64url_decode(sdk_attr), keys[:4]) == {'n': 'file.txt'}
        assert our_commands == sdk_commands
    asyncio.run(check())
