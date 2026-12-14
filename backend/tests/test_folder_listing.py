import asyncio
import html
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from telegram.error import RetryAfter

from megabot.bot import MegaRenamerBot, build_application
from megabot.client import MegaClient
from megabot.crypto import a32_to_b64, b64url_encode, encrypt_attr, encrypt_key
from megabot.folder_listing import FolderListError, folder_lines, list_folders, message_chunks
from megabot.inbox import Inbox
from megabot.manager import Manager, MissingSession
from test_manager import OWNER, run, update

GIB = 1073741824


def raw_node(handle, parent, kind, name, *, size=0, key_missing=False):
    master = [1, 2, 3, 4]
    key = [5, 6, 7, 8] if kind == 1 else [1, 2, 3, 4, 5, 6, 7, 8]
    k4 = key if kind == 1 else [key[i] ^ key[i + 4] for i in range(4)]
    row = {"h": handle, "p": parent, "t": kind, "u": "owner",
           "k": "" if key_missing else "owner:" + a32_to_b64(encrypt_key(key, master)),
           "a": b64url_encode(encrypt_attr({"n": name}, k4))}
    if kind == 0:
        row["s"] = size
    return row


def test_folder_inventory_shows_only_main_folders_and_includes_nested_sizes():
    async def check():
        nodes = [
            {"h": "drive", "t": 2}, {"h": "trash", "t": 4},
            raw_node("a", "drive", 1, "Movies & <TV>"),
            raw_node("b", "a", 1, "हिंदी ❤️"),
            raw_node("empty", "a", 1, "Empty"),
            raw_node("top-empty", "drive", 1, "Series"),
            raw_node("slash", "drive", 1, "Title/One"),
            raw_node("f1", "a", 0, "one.mkv", size=GIB),
            raw_node("f2", "b", 0, "two.mkv", size=GIB * 2),
            raw_node("rootfile", "drive", 0, "root.bin", size=GIB * 9),
            raw_node("trashfile", "trash", 0, "deleted.bin", size=GIB * 8),
        ]
        requests = []
        def respond(req):
            requests.append(json.loads(req.content))
            return httpx.Response(200, json=[{"f": nodes}])
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            client = MegaClient(http, "sid", [1, 2, 3, 4], "owner")
            rows = dict(await list_folders(client))
        assert rows == {"/Movies & <TV>": GIB * 3, "/Series": 0, "/Title/One": 0}
        assert requests == [[{"a": "f", "c": 1, "r": 1}]]
    asyncio.run(check())


@pytest.mark.parametrize("bad_node", [
    raw_node("f", "folder", 0, "unreadable", key_missing=True),
    {key: val for key, val in raw_node("f", "folder", 0, "missing-size").items() if key != "s"},
])
def test_incomplete_folder_data_is_not_shown_as_zero(bad_node):
    async def check():
        nodes = [{"h": "drive", "t": 2}, raw_node("folder", "drive", 1, "One"), bad_node]
        async with httpx.AsyncClient(transport=httpx.MockTransport(
                lambda req: httpx.Response(200, json=[{"f": nodes}]))) as http:
            with pytest.raises(FolderListError):
                await list_folders(MegaClient(http, "sid", [1, 2, 3, 4], "owner"))
    asyncio.run(check())


def test_long_bold_html_list_splits_without_truncation_or_exposing_markup():
    path = "/" + "<&😀" * 1800
    lines = folder_lines(path, GIB)
    chunks = list(message_chunks(lines))
    assert len(chunks) > 1
    assert all(len(chunk) <= 3500 and len(chunk.encode("utf-16-le")) // 2 <= 3500 for chunk in chunks)
    rebuilt = "".join(html.unescape(line.split("<b>", 1)[1].split("</b>", 1)[0].removesuffix(" — 1.00 GB"))
                      for chunk in chunks for line in chunk.splitlines())
    assert rebuilt == path
    assert "&lt;" in chunks[0] and "&amp;" in chunks[0]


def test_command_lists_only_each_users_accounts_and_reports_inaccessible_accounts():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        other_id = OWNER + 1
        other = Manager(bot, other_id)
        try:
            await store.update_user(other_id, authorized=True)
            await manager.db.mega_accounts.insert_many([
                {"id": "one", "label": "First <account>", "created_at": "1", "email": "1@example.invalid"},
                {"id": "bad", "label": "Offline", "created_at": "2", "email": "2@example.invalid"},
            ])
            await other.db.mega_accounts.insert_one(
                {"id": "other", "label": "Other user's account", "created_at": "1", "email": "3@example.invalid"})
            client = SimpleNamespace()
            async def get_client(account):
                if account["id"] == "bad":
                    raise MissingSession()
                return client
            req, ctx = update()
            with patch.object(manager, "account_client", side_effect=get_client), \
                 patch("megabot.manager.list_folders", new=AsyncMock(return_value=[("/Movies & TV", GIB)])):
                await manager.guard(manager.cmd_allfolders)(req, ctx)
            calls = req.effective_chat.send_message.await_args_list
            messages = [call.args[0] for call in calls]
            assert any("First &lt;account&gt;" in m and "<b>/Movies &amp; TV — 1.00 GB</b>" in m for m in messages)
            assert any("Offline" in m and "No valid session" in m for m in messages)
            assert not any("Other user" in m for m in messages)
            assert all(call.kwargs.get("parse_mode") == "HTML" for call in calls[1:])
        finally:
            await bot.http.aclose()
    run(check)


def test_folder_list_retries_a_telegram_rate_limit():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        try:
            await manager.db.mega_accounts.insert_one(
                {"id": "one", "label": "First", "created_at": "1", "email": "1@example.invalid"})
            req, ctx = update()
            req.effective_chat.send_message.side_effect = [None, RetryAfter(0), None]
            with patch.object(manager, "account_client", new=AsyncMock()), \
                 patch("megabot.manager.list_folders", new=AsyncMock(return_value=[("/One", GIB)])):
                await manager.guard(manager.cmd_allfolders)(req, ctx)
            assert req.effective_chat.send_message.await_count == 3
            assert req.effective_chat.send_message.await_args.args[0].count("1.00 GB") == 1
        finally:
            await bot.http.aclose()
    run(check)


def test_existing_assistant_opt_in_is_ignored_and_plain_text_goes_to_inbox():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        try:
            await manager.set_state(assistant_enabled=True, assistant_provider="gemini")
            req, ctx = update(message_text="Hello, please save this")
            with patch.object(bot.http, "post", new=AsyncMock()) as post:
                await manager.guard(manager.on_text)(req, ctx)
                post.assert_not_awaited()
            items = await Inbox(manager).items.find({"user_id": OWNER}).to_list(10)
            assert len(items) == 1
            assert await Inbox(manager).payload(items[0]) == b"Hello, please save this"
            app = build_application("1234:synthetic", store, OWNER)
            try:
                commands = {name for handler in app.handlers[0] for name in getattr(handler, "commands", ())}
                assert "assistant" not in commands and "allfolders" in commands
            finally:
                await app.post_shutdown(app)
        finally:
            await bot.http.aclose()
    run(check)
