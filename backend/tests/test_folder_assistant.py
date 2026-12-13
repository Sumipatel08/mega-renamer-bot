import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from megabot.bot import MegaRenamerBot
from megabot.client import Node, Tree
from megabot.folder_assistant import AssistantUnavailable, FolderAssistant, supplied_name
from megabot.inbox import Inbox
from megabot.manager import Manager
from test_manager import OWNER, run, update


@pytest.fixture(autouse=True)
def existing_openai_provider(monkeypatch):
    # Preserve coverage of the previous provider; Gemini tests select it explicitly.
    monkeypatch.setenv("ASSISTANT_PROVIDER", "openai")


def folder(handle, parent, name):
    return Node(handle, parent, 1, name, {"n": name}, [1, 2, 3, 4], [1, 2, 3, 4])


def tree_fixture():
    tree = Tree(root="drive")
    for node in [folder("root", "drive", "Imported"), folder("films", "root", "Films"),
                 folder("nested", "films", "Series"), folder("outside", "drive", "Outside")]:
        tree.add(node)
    return tree


async def prepare(store, uid=OWNER):
    bot = MegaRenamerBot(store, OWNER)
    manager = Manager(bot, uid)
    await manager.db.mega_accounts.insert_one({"id": "account", "email": "synthetic@example.invalid", "label": "Test"})
    await manager.set_state(assistant_enabled=True, assistant_provider=FolderAssistant.provider(),
                            last_import={"account_id": "account", "handle": "root"})
    return bot, manager


def response(intent, target=None, new_name=None):
    return {"intent": intent, "target": target, "new_name": new_name}


def test_assistant_uses_structured_api_and_rejects_invented_names(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-test-key")
    async def check(store):
        bot, manager = await prepare(store)
        original = bot.http
        requests = []
        def transport(req):
            requests.append(req)
            data = json.loads(req.content)
            assert data["store"] is False
            assert data["text"]["format"]["strict"] is True
            assert "root" not in data["input"][1]["content"]
            body = {"status": "completed", "output": [{"type": "message", "content": [
                {"type": "output_text", "text": json.dumps(response("rename", "Films", "INVENTED"))}]}]}
            return httpx.Response(200, json=body)
        bot.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        try:
            result = await FolderAssistant(manager).interpret("Films ka naam badal do", None)
            assert result == response("rename", "Films", None)
            assert len(requests) == 1
        finally:
            await bot.http.aclose()
            await original.aclose()
    run(check)


def test_default_gemini_uses_structured_api_without_sending_key_in_url(monkeypatch):
    monkeypatch.delenv("ASSISTANT_PROVIDER", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-gemini-key")
    async def check(store):
        bot, manager = await prepare(store)
        original = bot.http
        calls = []
        def transport(req):
            calls.append(req)
            assert req.url.host == "generativelanguage.googleapis.com"
            assert req.url.path.endswith("/models/gemini-3.8-flash:generateContent")
            assert "synthetic-gemini-key" not in str(req.url)
            assert req.headers["x-goog-api-key"] == "synthetic-gemini-key"
            body = json.loads(req.content)
            assert body["generationConfig"]["responseMimeType"] == "application/json"
            assert body["generationConfig"]["responseJsonSchema"]["additionalProperties"] is False
            assert "root" not in body["contents"][0]["parts"][0]["text"]
            payload = {"candidates": [{"finishReason": "STOP", "content": {"parts": [
                {"text": json.dumps(response("rename", "Films", "INVENTED"))}]}}]}
            return httpx.Response(200, json=payload)
        bot.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        try:
            assert FolderAssistant.provider() == "gemini"
            assert await FolderAssistant(manager).interpret("Films ka naam badlo", None) == response("rename", "Films", None)
            assert len(calls) == 1
        finally:
            await bot.http.aclose()
            await original.aclose()
    run(check)


def test_no_fallback_to_paid_openai_and_unknown_provider_is_disabled(monkeypatch):
    monkeypatch.delenv("ASSISTANT_PROVIDER", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-openai-key")
    assert FolderAssistant.provider() == "gemini"
    assert not FolderAssistant.configured()
    monkeypatch.setenv("ASSISTANT_PROVIDER", "unknown")
    assert not FolderAssistant.configured()


def test_switch_to_gemini_requires_new_user_opt_in(monkeypatch):
    monkeypatch.setenv("ASSISTANT_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-gemini-key")
    async def check(store):
        bot, manager = await prepare(store)
        try:
            # Earlier versions stored an enabled flag but no provider.
            await manager.db.bot_state.update_one({"_id": "owner"}, {"$unset": {"assistant_provider": ""}})
            with patch.object(FolderAssistant, "interpret", new=AsyncMock()) as ai:
                for provider in (None, "openai"):
                    if provider:
                        await manager.set_state(assistant_enabled=True, assistant_provider=provider)
                    req, ctx = update(message_text="private text")
                    await manager.guard(manager.on_text)(req, ctx)
                ai.assert_not_awaited()
            assert await Inbox(manager).items.count_documents({"user_id": OWNER}) == 2
            req, ctx = update(args=["on"])
            await manager.guard(manager.cmd_assistant)(req, ctx)
            state = await manager.get_state()
            assert state["assistant_provider"] == "gemini" and state["assistant_enabled"]
            assert "Google" in req.message.reply_text.await_args.args[0]
        finally:
            await bot.http.aclose()
    run(check)


def test_gemini_quota_error_never_attempts_rename(monkeypatch):
    monkeypatch.setenv("ASSISTANT_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-gemini-key")
    async def check(store):
        bot, manager = await prepare(store)
        original = bot.http
        calls = []
        def transport(req):
            calls.append(req)
            return httpx.Response(429, json={"error": {"status": "RESOURCE_EXHAUSTED"}})
        bot.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        try:
            req, ctx = update(message_text="Films ko New karo")
            with patch.object(manager, "account_client", new=AsyncMock()) as client:
                await manager.guard(manager.on_text)(req, ctx)
                client.assert_not_awaited()
            assert len(calls) == 1
            assert "quota" in req.message.reply_text.await_args_list[0].args[0]
            assert await Inbox(manager).items.count_documents({"user_id": OWNER}) == 1
        finally:
            await bot.http.aclose()
            await original.aclose()
    run(check)


def test_gemini_blocked_or_incomplete_response_never_executes(monkeypatch):
    monkeypatch.setenv("ASSISTANT_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-gemini-key")
    async def check(store):
        bot, manager = await prepare(store)
        original = bot.http
        replies = [
            {"promptFeedback": {"blockReason": "SAFETY"}},
            {"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": [
                {"text": json.dumps(response("rename", "Films", "New"))}]}}]},
        ]
        def transport(req):
            return httpx.Response(200, json=replies.pop(0))
        bot.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        try:
            with patch.object(manager, "account_client", new=AsyncMock()) as client:
                for _ in range(2):
                    req, ctx = update(message_text="Films ko New karo")
                    await manager.guard(manager.on_text)(req, ctx)
                client.assert_not_awaited()
            assert len(replies) == 0
        finally:
            await bot.http.aclose()
            await original.aclose()
    run(check)


def test_extracted_name_must_match_complete_user_words():
    assert supplied_name("Films", ["films ka naam new karo"])
    assert not supplied_name("Film", ["films ka naam new karo"])
    assert not supplied_name("New", ["newest karo"])


def test_assistant_cannot_enable_without_api_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        try:
            req, ctx = update(args=["on"])
            await manager.guard(manager.cmd_assistant)(req, ctx)
            assert "OPENAI_API_KEY" in req.message.reply_text.await_args.args[0]
            assert not (await manager.get_state()).get("assistant_enabled")
        finally:
            await bot.http.aclose()
    run(check)


def test_assistant_requires_opt_in_and_plain_text_stays_in_inbox(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-test-key")
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        try:
            req, ctx = update(message_text="hello")
            with patch.object(FolderAssistant, "interpret", new=AsyncMock()) as ai:
                await manager.guard(manager.on_text)(req, ctx)
                ai.assert_not_awaited()
            assert await Inbox(manager).items.count_documents({"user_id": OWNER}) == 1
            req, ctx = update(args=["on"])
            await manager.guard(manager.cmd_assistant)(req, ctx)
            assert (await manager.get_state())["assistant_enabled"] is True
            req, ctx = update(args=["off"])
            await manager.guard(manager.cmd_assistant)(req, ctx)
            assert (await manager.get_state())["assistant_enabled"] is False
        finally:
            await bot.http.aclose()
    run(check)


def test_multiturn_rename_last_import_without_touching_other_folders(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-test-key")
    async def check(store):
        bot, manager = await prepare(store)
        tree = tree_fixture()
        async def rename(items):
            node, name = items[0]
            node.name = name
            return [(node, name)], 0
        client = SimpleNamespace(fetch_tree=AsyncMock(return_value=tree), rename_many=AsyncMock(side_effect=rename))
        responses = [response("rename"), response("rename", "Films"), response("rename", "Films", "Cinema")]
        try:
            with patch.object(manager, "account_client", new=AsyncMock(return_value=client)), \
                    patch.object(FolderAssistant, "interpret", new=AsyncMock(side_effect=responses)):
                req, ctx = update(message_text="Andar wale folder ka naam badal do")
                await manager.guard(manager.on_text)(req, ctx)
                assert "Kaunsa" in req.message.reply_text.await_args.args[0]
                raw = (await manager.get_state())["assistant_pending"]
                assert "Films" not in raw
                req, ctx = update(message_text="Films")
                await manager.guard(manager.on_text)(req, ctx)
                assert "naya naam" in req.message.reply_text.await_args.args[0]
                req, ctx = update(message_text="Cinema")
                await manager.guard(manager.on_text)(req, ctx)
                assert "Films" in req.message.reply_text.await_args.args[0]
                client.rename_many.assert_awaited_once()
                assert tree.nodes["films"].name == "Cinema"
                assert tree.nodes["outside"].name == "Outside"
                assert (await manager.get_state())["assistant_pending"] is None
        finally:
            await bot.http.aclose()
    run(check)


def test_assistant_never_renames_ambiguous_or_outside_folders(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-test-key")
    async def check(store):
        bot, manager = await prepare(store)
        tree = tree_fixture()
        tree.add(folder("dupe", "nested", "Films"))
        client = SimpleNamespace(fetch_tree=AsyncMock(return_value=tree), rename_many=AsyncMock())
        try:
            with patch.object(manager, "account_client", new=AsyncMock(return_value=client)), \
                    patch.object(FolderAssistant, "interpret", new=AsyncMock(side_effect=[
                        response("rename", "Films", "New"), response("rename", "Outside", "New")])):
                req, ctx = update(message_text="Films ko New karo")
                await manager.guard(manager.on_text)(req, ctx)
                assert "exact naam ya path" in req.message.reply_text.await_args.args[0]
                await manager.set_state(assistant_pending=None)
                req, ctx = update(message_text="Outside ko New karo")
                await manager.guard(manager.on_text)(req, ctx)
                assert "nahi mila" in req.message.reply_text.await_args.args[0]
                client.rename_many.assert_not_awaited()
        finally:
            await bot.http.aclose()
    run(check)


def test_list_is_scoped_and_ordinary_text_keeps_inbox_behavior(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-test-key")
    async def check(store):
        bot, manager = await prepare(store)
        client = SimpleNamespace(fetch_tree=AsyncMock(return_value=tree_fixture()), rename_many=AsyncMock())
        try:
            with patch.object(manager, "account_client", new=AsyncMock(return_value=client)), \
                    patch.object(FolderAssistant, "interpret", new=AsyncMock(side_effect=[response("list"), response("other")])):
                req, ctx = update(message_text="last link ke folders dikhao")
                await manager.guard(manager.on_text)(req, ctx)
                text = req.message.reply_text.await_args.args[0]
                assert "Films" in text and "Outside" not in text and "Series" not in text
                req, ctx = update(message_text="Promo text for my channel")
                await manager.guard(manager.on_text)(req, ctx)
                doc = await Inbox(manager).items.find_one({"user_id": OWNER})
                assert await Inbox(manager).payload(doc) == b"Promo text for my channel"
                client.rename_many.assert_not_awaited()
        finally:
            await bot.http.aclose()
    run(check)


def test_instruction_waits_for_active_job_and_is_processed(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-test-key")
    async def check(store):
        bot, manager = await prepare(store)
        client = SimpleNamespace(fetch_tree=AsyncMock(return_value=tree_fixture()), rename_many=AsyncMock())
        await manager.lock.acquire()
        try:
            req, ctx = update(message_text="folders dikhao")
            with patch.object(manager, "account_client", new=AsyncMock(return_value=client)), \
                    patch.object(FolderAssistant, "interpret", new=AsyncMock(return_value=response("list"))) as ai:
                task = asyncio.create_task(manager.guard(manager.on_text)(req, ctx))
                for _ in range(1000):
                    if req.effective_chat.send_message.await_count:
                        break
                    await asyncio.sleep(.001)
                assert "process hoga" in req.effective_chat.send_message.await_args.args[0]
                ai.assert_not_awaited()
                manager.lock.release()
                await asyncio.wait_for(task, 3)
                ai.assert_awaited_once()
                assert "Films" in req.message.reply_text.await_args.args[0]
        finally:
            if manager.lock.locked():
                manager.lock.release()
            await bot.http.aclose()
    run(check)


def test_uncertain_write_is_not_retried_and_provider_failure_saves_inbox(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-test-key")
    async def check(store):
        bot, manager = await prepare(store)
        client = SimpleNamespace(fetch_tree=AsyncMock(return_value=tree_fixture()), rename_many=AsyncMock(side_effect=TimeoutError()))
        try:
            with patch.object(manager, "account_client", new=AsyncMock(return_value=client)), \
                    patch.object(FolderAssistant, "interpret", new=AsyncMock(return_value=response("rename", "Films", "New"))):
                req, ctx = update(message_text="Films ko New karo")
                await manager.guard(manager.on_text)(req, ctx)
                assert "confirm nahi hua" in req.message.reply_text.await_args.args[0]
                client.rename_many.assert_awaited_once()
                assert (await manager.get_state())["assistant_pending"] is None
            with patch.object(FolderAssistant, "interpret", new=AsyncMock(side_effect=AssistantUnavailable)):
                req, ctx = update(message_text="normal text")
                await manager.guard(manager.on_text)(req, ctx)
                assert await Inbox(manager).items.count_documents({"user_id": OWNER}) == 1
        finally:
            await bot.http.aclose()
    run(check)


def test_redelivered_telegram_instruction_is_not_replayed(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-test-key")
    async def check(store):
        bot, manager = await prepare(store)
        client = SimpleNamespace(fetch_tree=AsyncMock(return_value=tree_fixture()), rename_many=AsyncMock(side_effect=TimeoutError()))
        try:
            with patch.object(manager, "account_client", new=AsyncMock(return_value=client)), \
                    patch.object(FolderAssistant, "interpret", new=AsyncMock(return_value=response("rename", "Films", "New"))):
                for _ in range(2):
                    req, ctx = update(message_text="Films ko New karo")
                    req.message.message_id = 123
                    req.effective_chat.id = OWNER
                    await manager.guard(manager.on_text)(req, ctx)
                client.rename_many.assert_awaited_once()
                assert "pehle receive" in req.message.reply_text.await_args.args[0]
                assert (await store.db.assistant_actions.find_one({"user_id": OWNER}))["state"] == "uncertain"
        finally:
            await bot.http.aclose()
    run(check)


def test_database_failure_after_claim_does_not_start_rename(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-test-key")
    async def check(store):
        bot, manager = await prepare(store)
        client = SimpleNamespace(fetch_tree=AsyncMock(return_value=tree_fixture()), rename_many=AsyncMock())
        try:
            req, ctx = update(message_text="Films ko New karo")
            with patch.object(manager, "account_client", new=AsyncMock(return_value=client)), \
                    patch.object(manager, "set_state", new=AsyncMock(side_effect=RuntimeError("database unavailable"))), \
                    patch.object(FolderAssistant, "interpret", new=AsyncMock(return_value=response("rename", "Films", "New"))):
                await manager.guard(manager.on_text)(req, ctx)
                client.rename_many.assert_not_awaited()
                assert "shuru nahi kiya" in req.message.reply_text.await_args.args[0]
                assert (await store.db.assistant_actions.find_one({"user_id": OWNER}))["state"] == "running"
        finally:
            await bot.http.aclose()
    run(check)


def test_last_import_is_private_to_each_approved_user(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-test-key")
    async def check(store):
        bot, owner = await prepare(store)
        uid = OWNER + 1
        try:
            await store.update_user(uid, authorized=True)
            other = Manager(bot, uid)
            await other.set_state(assistant_enabled=True, assistant_provider=FolderAssistant.provider())
            req, ctx = update(owner=uid, message_text="Films ko New karo")
            with patch.object(FolderAssistant, "interpret", new=AsyncMock(return_value=response("rename", "Films", "New"))), \
                    patch.object(other, "account_client", new=AsyncMock()) as client:
                await other.guard(other.on_text)(req, ctx)
                assert "Pehle naya" in req.message.reply_text.await_args.args[0]
                client.assert_not_awaited()
        finally:
            await bot.http.aclose()
    run(check)


def test_failed_new_link_clears_old_context():
    async def check(store):
        bot, manager = await prepare(store)
        try:
            await manager.set_state(assistant_pending="old request")
            req, _ = update()
            with patch.object(manager, "run", new=AsyncMock(side_effect=RuntimeError("unavailable"))):
                assert not await manager.save_link(req, "https://mega.nz/folder/ABCDEFGH#key", account={"id": "account", "label": "Test"})
            state = await manager.get_state()
            assert state["last_import"] is None and state["assistant_pending"] is None
        finally:
            await bot.http.aclose()
    run(check)


def test_revoked_user_cannot_rename_after_provider_response(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-test-key")
    async def check(store):
        uid = OWNER + 1
        bot, manager = await prepare(store, uid)
        client = SimpleNamespace(fetch_tree=AsyncMock(return_value=tree_fixture()), rename_many=AsyncMock())
        try:
            await store.update_user(uid, authorized=True)
            req, ctx = update(owner=uid, message_text="Films ko New karo")
            with patch.object(manager, "account_client", new=AsyncMock(return_value=client)), \
                    patch.object(bot, "user", new=AsyncMock(side_effect=[{"authorized": True}, {"authorized": True}, {"authorized": False}])), \
                    patch.object(FolderAssistant, "interpret", new=AsyncMock(return_value=response("rename", "Films", "New"))):
                await manager.guard(manager.on_text)(req, ctx)
                assert "revoke" in req.message.reply_text.await_args.args[0]
                client.rename_many.assert_not_awaited()
        finally:
            await bot.http.aclose()
    run(check)
