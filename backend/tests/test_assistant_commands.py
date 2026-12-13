import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as K

from megabot import manager_service as ms
from megabot.assistant_commands import COMMANDS
from megabot.client import Node
from megabot.folder_assistant import FolderAssistant
from megabot.inbox import Inbox
from test_folder_assistant import prepare, response, tree_fixture
from test_manager import OWNER, run, update


def test_existing_manager_commands_are_mapped():
    from megabot.manager import MANAGER_COMMANDS
    assert set(MANAGER_COMMANDS) <= COMMANDS


@pytest.fixture(autouse=True)
def gemini(monkeypatch):
    monkeypatch.setenv("ASSISTANT_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-key")


def command(name, arg=None):
    return response("command", name, arg)


def test_ai_routes_literal_prefix_and_manual_commands_still_work():
    async def check(store):
        bot, manager = await prepare(store)
        try:
            req, ctx = update(message_text="prefix @Channel [TG] set karo")
            with patch.object(FolderAssistant, "interpret", new=AsyncMock(return_value=command("prefix", "@Channel [TG]"))):
                await manager.guard(manager.on_text)(req, ctx)
            assert (await store.get_user(OWNER))["prefix"] == "@Channel [TG]"
            req, ctx = update(args=["on"])
            with patch.object(FolderAssistant, "interpret", new=AsyncMock()) as ai:
                await manager.guard(manager.cmd_autocreate)(req, ctx)
                ai.assert_not_awaited()
            assert (await manager.get_state())["auto_create"] is True
            req, ctx = update(args=["off"])
            await manager.guard(manager.cmd_assistant)(req, ctx)
            req, ctx = update(message_text="hello as before")
            with patch.object(FolderAssistant, "interpret", new=AsyncMock()) as ai:
                await manager.guard(manager.on_text)(req, ctx)
                ai.assert_not_awaited()
            assert await Inbox(manager).items.count_documents({"user_id": OWNER}) == 1
        finally:
            await bot.http.aclose()
    run(check)


def test_fabricated_argument_and_unrequested_toggle_never_change_state():
    async def check(store):
        bot, manager = await prepare(store)
        try:
            for text, result in [("prefix set karo", command("prefix", "Invented")),
                                 ("auto switch batao", command("auto", "on")),
                                 ("auto switch batao", command("auto", "toggle")),
                                 ("auto on hai?", command("auto", "on")),
                                 ("auto on status check karo", command("auto", "on")),
                                 ("auto band mat karo", command("auto", "off"))]:
                req, ctx = update(message_text=text)
                with patch.object(FolderAssistant, "interpret", new=AsyncMock(return_value=result)):
                    await manager.guard(manager.on_text)(req, ctx)
                assert "koi change nahi hua" in req.effective_chat.send_message.await_args.args[0]
                assert not (await manager.get_state()).get("assistant_command_pending")
            assert not (await store.get_user(OWNER) or {}).get("prefix")
            assert not (await manager.get_state()).get("auto_switch")
        finally:
            await bot.http.aclose()
    run(check)


def test_missing_command_argument_is_clarified_and_cannot_switch_actions():
    async def check(store):
        bot, manager = await prepare(store)
        try:
            with patch.object(FolderAssistant, "interpret", new=AsyncMock(side_effect=[
                command("prefix"), command("update"), command("prefix", "@Channel")])) as ai, \
                    patch.object(bot.updater, "request", new=AsyncMock()) as updater:
                req, ctx = update(message_text="prefix badal do")
                await manager.guard(manager.on_text)(req, ctx)
                state = await manager.get_state()
                assert "prefix" not in state["assistant_command_pending"]
                req, ctx = update(message_text="update karo")
                await manager.guard(manager.on_text)(req, ctx)
                assert "/assistant cancel" in req.message.reply_text.await_args.args[0]
                updater.assert_not_awaited()
                req, ctx = update(message_text="@Channel")
                await manager.guard(manager.on_text)(req, ctx)
                assert (await store.get_user(OWNER))["prefix"] == "@Channel"
                assert ai.await_args.args[1] == {"command": "prefix"}
                assert (await manager.get_state())["assistant_command_pending"] is None
        finally:
            await bot.http.aclose()
    run(check)


def test_negative_request_never_runs_rename_even_if_model_misclassifies():
    async def check(store):
        bot, manager = await prepare(store)
        try:
            with patch.object(FolderAssistant, "interpret", new=AsyncMock(side_effect=[
                response("rename", "Films", "New"),
                command("rename_folder", json.dumps({"from": "Films", "to": "New"}))])), \
                    patch.object(manager, "account_client", new=AsyncMock()) as client:
                req, ctx = update(message_text="Films ko New mat karo")
                await manager.guard(manager.on_text)(req, ctx)
                assert "koi rename nahi hua" in req.message.reply_text.await_args.args[0]
                req, ctx = update(message_text="Films ko New mat karo")
                await manager.guard(manager.on_text)(req, ctx)
                assert "koi change nahi hua" in req.effective_chat.send_message.await_args.args[0]
                client.assert_not_awaited()
        finally:
            await bot.http.aclose()
    run(check)


def test_ai_can_switch_itself_off_and_change_job_settings():
    async def check(store):
        bot, manager = await prepare(store)
        try:
            with patch.object(FolderAssistant, "interpret", new=AsyncMock(side_effect=[
                command("job_files", "off"), command("assistant", "off")])):
                req, ctx = update(message_text="job files off karo")
                await manager.guard(manager.on_text)(req, ctx)
                assert (await manager.job_settings())["files"] is False
                req, ctx = update(message_text="AI off karo")
                await manager.guard(manager.on_text)(req, ctx)
                assert (await manager.get_state())["assistant_enabled"] is False
            req, ctx = update(message_text="normal text")
            with patch.object(FolderAssistant, "interpret", new=AsyncMock()) as ai:
                await manager.guard(manager.on_text)(req, ctx)
                ai.assert_not_awaited()
            assert await Inbox(manager).items.count_documents({"user_id": OWNER}) == 1
        finally:
            await bot.http.aclose()
    run(check)


def test_ai_can_be_turned_off_while_waiting_for_an_argument():
    async def check(store):
        bot, manager = await prepare(store)
        try:
            with patch.object(FolderAssistant, "interpret", new=AsyncMock(side_effect=[
                command("prefix"), command("assistant", "off")])):
                req, ctx = update(message_text="prefix badal do")
                await manager.guard(manager.on_text)(req, ctx)
                assert (await manager.get_state())["assistant_command_pending"]
                req, ctx = update(message_text="AI off karo")
                await manager.guard(manager.on_text)(req, ctx)
                state = await manager.get_state()
                assert state["assistant_enabled"] is False
                assert state["assistant_command_pending"] is None
        finally:
            await bot.http.aclose()
    run(check)


def test_owner_only_actions_and_rename_preview_keep_existing_guards():
    async def check(store):
        bot, manager = await prepare(store)
        try:
            await store.update_user(OWNER, prefix="Channel", session="stored")
            req, ctx = update(message_text="rename start karo")
            with patch.object(FolderAssistant, "interpret", new=AsyncMock(return_value=command("rename"))), \
                    patch.object(bot, "run_rename", new=AsyncMock()) as preview:
                await manager.guard(manager.on_text)(req, ctx)
                preview.assert_awaited_once()
                assert not bot.busy_accounts
            uid = OWNER + 1
            await store.update_user(uid, authorized=True)
            from megabot.manager import Manager
            member = Manager(bot, uid)
            await member.set_state(assistant_enabled=True, assistant_provider="gemini")
            req, ctx = update(owner=uid, message_text="update karo")
            with patch.object(FolderAssistant, "interpret", new=AsyncMock(return_value=command("update"))), \
                    patch.object(bot.updater, "request", new=AsyncMock()) as updater:
                await member.guard(member.on_text)(req, ctx)
                updater.assert_not_awaited()
                assert "owner" in req.effective_chat.send_message.await_args.args[0]
            req, ctx = update(owner=uid, message_text="123456 ko authorize karo")
            with patch.object(FolderAssistant, "interpret", new=AsyncMock(return_value=command("auth", "123456"))), \
                    patch.object(bot, "set_auth", new=AsyncMock()) as authorize:
                await member.guard(member.on_text)(req, ctx)
                authorize.assert_not_awaited()
        finally:
            await bot.http.aclose()
    run(check)


def test_update_dispatch_releases_manager_lock_and_deduplicates():
    async def check(store):
        bot, manager = await prepare(store)
        bot.manager = manager
        try:
            async def perform(req, ctx):
                assert not manager.lock.locked()
                assert not bot.updater.busy()
            with patch.object(FolderAssistant, "interpret", new=AsyncMock(return_value=command("update"))), \
                    patch.object(bot.updater, "request", new=AsyncMock(side_effect=perform)) as updater:
                for _ in range(2):
                    req, ctx = update(message_text="update karo")
                    req.message.message_id = 123
                    req.effective_chat.id = OWNER
                    await manager.guard(manager.on_text)(req, ctx)
                updater.assert_awaited_once()
                assert "pehle receive" in req.effective_chat.send_message.await_args.args[0]
        finally:
            await bot.http.aclose()
    run(check)


def test_update_status_question_cannot_start_update_on_model_error():
    async def check(store):
        bot, manager = await prepare(store)
        try:
            req, ctx = update(message_text="update status check karo")
            with patch.object(FolderAssistant, "interpret", new=AsyncMock(return_value=command("update"))), \
                    patch.object(bot.updater, "request", new=AsyncMock()) as updater:
                await manager.guard(manager.on_text)(req, ctx)
                updater.assert_not_awaited()
                assert "koi change nahi hua" in req.effective_chat.send_message.await_args.args[0]
        finally:
            await bot.http.aclose()
    run(check)


def test_credentials_are_not_sent_to_ai():
    async def check(store):
        bot, manager = await prepare(store)
        try:
            req, ctx = update(message_text="login name@example.invalid password fake-secret")
            with patch.object(FolderAssistant, "interpret", new=AsyncMock()) as ai:
                await manager.guard(manager.on_text)(req, ctx)
                ai.assert_not_awaited()
            assert "/login" in req.message.reply_text.await_args.args[0]
            assert await Inbox(manager).items.count_documents({"user_id": OWNER}) == 0
        finally:
            await bot.http.aclose()
    run(check)


def test_login_intent_offers_private_command_without_attempting_login():
    async def check(store):
        bot, manager = await prepare(store)
        try:
            req, ctx = update(message_text="account login karwao")
            with patch.object(FolderAssistant, "interpret", new=AsyncMock(return_value=command("login"))), \
                    patch.object(bot, "login", new=AsyncMock()) as login:
                await manager.guard(manager.on_text)(req, ctx)
                login.assert_not_awaited()
                assert "/login email password" in req.effective_chat.send_message.await_args.args[0]
        finally:
            await bot.http.aclose()
    run(check)


def test_folder_delete_and_account_removal_keep_confirmation_buttons():
    async def check(store):
        bot, manager = await prepare(store)
        client = type("Client", (), {"fetch_tree": AsyncMock(return_value=tree_fixture())})()
        try:
            with patch.object(manager, "account_client", new=AsyncMock(return_value=client)), \
                    patch.object(FolderAssistant, "interpret", new=AsyncMock(side_effect=[
                        command("delete_folder", "Films"), command("remove_account", "Test")])):
                req, ctx = update(message_text="Films folder delete karo")
                await manager.guard(manager.on_text)(req, ctx)
                buttons = req.effective_chat.send_message.await_args.kwargs["reply_markup"].inline_keyboard
                assert buttons[0][0].callback_data == "dx:account:films"
                req, ctx = update(message_text="Test account hatao")
                await manager.guard(manager.on_text)(req, ctx)
                buttons = req.effective_chat.send_message.await_args.kwargs["reply_markup"].inline_keyboard
                assert buttons[0][0].callback_data == "rx:account"
                assert await manager.get_account("account") is not None
        finally:
            await bot.http.aclose()
    run(check)


def test_active_account_folder_actions_extend_beyond_last_import():
    async def check(store):
        bot, manager = await prepare(store)
        client = type("Client", (), {"fetch_tree": AsyncMock(return_value=tree_fixture()), "rename_many": AsyncMock()})()
        try:
            with patch.object(manager, "account_client", new=AsyncMock(return_value=client)), \
                    patch.object(FolderAssistant, "interpret", new=AsyncMock(return_value=command("delete_folder", "Outside"))):
                req, ctx = update(message_text="Outside folder delete karo")
                await manager.guard(manager.on_text)(req, ctx)
                buttons = req.effective_chat.send_message.await_args.kwargs["reply_markup"].inline_keyboard
                assert buttons[0][0].callback_data == "dx:account:outside"
                client.rename_many.assert_not_awaited()
        finally:
            await bot.http.aclose()
    run(check)


def test_rename_in_active_account_uses_exact_user_names():
    async def check(store):
        bot, manager = await prepare(store)
        client = type("Client", (), {"fetch_tree": AsyncMock(return_value=tree_fixture()), "rename_many": AsyncMock(return_value=([("ok", "x")], 0))})()
        try:
            with patch.object(manager, "account_client", new=AsyncMock(return_value=client)), \
                    patch.object(FolderAssistant, "interpret", new=AsyncMock(return_value=command("rename_folder", json.dumps({"from": "Outside", "to": "New"})))):
                req, ctx = update(message_text="Outside ka naam New karo")
                await manager.guard(manager.on_text)(req, ctx)
                client.rename_many.assert_awaited_once()
                assert client.rename_many.await_args.args[0][0][0].h == "outside"
                assert client.rename_many.await_args.args[0][0][1] == "New"
        finally:
            await bot.http.aclose()
    run(check)


def test_file_actions_keep_scope_and_delete_confirmation():
    async def check(store):
        bot, manager = await prepare(store)
        tree = tree_fixture()
        tree.add(Node("file1", "films", 0, "clip.mkv", {"n": "clip.mkv"}, [1] * 8, [1] * 4))
        client = type("Client", (), {"fetch_tree": AsyncMock(return_value=tree), "rename_many": AsyncMock(return_value=([("ok", "x")], 0))})()
        try:
            with patch.object(manager, "account_client", new=AsyncMock(return_value=client)), \
                    patch.object(FolderAssistant, "interpret", new=AsyncMock(side_effect=[
                        command("rename_file", json.dumps({"from": "clip.mkv", "to": "new.mkv"})),
                        command("delete_file", "clip.mkv")])):
                req, ctx = update(message_text="clip.mkv ka naam new.mkv karo")
                await manager.guard(manager.on_text)(req, ctx)
                assert client.rename_many.await_args.args[0][0][0].h == "file1"
                req, ctx = update(message_text="clip.mkv delete karo")
                await manager.guard(manager.on_text)(req, ctx)
                buttons = req.effective_chat.send_message.await_args.kwargs["reply_markup"].inline_keyboard
                assert buttons[0][0].callback_data == "dx:account:file1"
        finally:
            await bot.http.aclose()
    run(check)


def test_move_and_inbox_selection_are_scoped_to_user():
    async def check(store):
        bot, manager = await prepare(store)
        client = type("Client", (), {"fetch_tree": AsyncMock(return_value=tree_fixture())})()
        try:
            req, _ = update()
            await Inbox(manager).save(req, "promo.txt", b"demo", "text")
            with patch.object(manager, "account_client", new=AsyncMock(return_value=client)), \
                    patch.object(manager, "run", new=AsyncMock()) as operation, \
                    patch.object(FolderAssistant, "interpret", new=AsyncMock(side_effect=[
                        command("move_folder", json.dumps({"from": "Series", "to": "Films"})),
                        command("select_promo", "promo.txt")])):
                req, ctx = update(message_text="Series ko Films mein move karo")
                await manager.guard(manager.on_text)(req, ctx)
                assert operation.await_args.args[1:] == (ms.move_node, "nested", "films")
                req, ctx = update(message_text="promo.txt ko promo banao")
                await manager.guard(manager.on_text)(req, ctx)
                item = await Inbox(manager).items.find_one({"user_id": OWNER})
                assert (await manager.get_state())["promotion_item_id"] == item["_id"]
        finally:
            await bot.http.aclose()
    run(check)


def test_natural_auto_cancel_interrupts_busy_job_without_provider_call():
    async def check(store):
        bot, manager = await prepare(store)
        manager.auto_cancel = asyncio.Event()
        await manager.lock.acquire()
        try:
            req, ctx = update(message_text="auto job band karo")
            with patch.object(FolderAssistant, "interpret", new=AsyncMock()) as ai:
                await manager.guard(manager.on_text)(req, ctx)
                ai.assert_not_awaited()
            assert manager.auto_cancel.is_set()
        finally:
            manager.lock.release()
            await bot.http.aclose()
    run(check)


def test_stopping_inbox_auto_does_not_cancel_automatic_folder_job():
    async def check(store):
        bot, manager = await prepare(store)
        manager.auto_cancel = asyncio.Event()
        await manager.lock.acquire()
        try:
            req, ctx = update(message_text="auto upload band karo")
            with patch.object(FolderAssistant, "interpret", new=AsyncMock(return_value=command("inboxauto", "off"))) as ai:
                task = asyncio.create_task(manager.guard(manager.on_text)(req, ctx))
                for _ in range(1000):
                    if req.effective_chat.send_message.await_count:
                        break
                    await asyncio.sleep(.001)
                assert not manager.auto_cancel.is_set()
                manager.lock.release()
                await asyncio.wait_for(task, 3)
                ai.assert_awaited_once()
                assert not manager.auto_cancel.is_set()
        finally:
            if manager.lock.locked():
                manager.lock.release()
            await bot.http.aclose()
    run(check)


def test_reply_haan_confirms_only_the_bots_own_confirmation():
    async def check(store):
        bot, manager = await prepare(store)
        try:
            reply = SimpleNamespace(from_user=SimpleNamespace(id=999), chat=SimpleNamespace(id=OWNER),
                                    reply_markup=K([[B("Haan", callback_data="rx:account"), B("Nahi", callback_data="accs")]]),
                                    edit_text=AsyncMock(), photo=(), reply_text=AsyncMock())
            req, ctx = update(message_text="haan")
            req.message.reply_to_message = reply
            req.message.message_id = 777
            req.effective_chat.id = OWNER
            ctx.bot = SimpleNamespace(id=999)
            with patch.object(FolderAssistant, "interpret", new=AsyncMock()) as ai:
                await manager.guard(manager.on_text)(req, ctx)
                ai.assert_not_awaited()
            assert await manager.get_account("account") is None
            reply.edit_text.assert_awaited_once()
            # Re-delivering the same confirmation does not execute it twice.
            await manager.guard(manager.on_text)(req, ctx)
            assert "pehle receive" in req.effective_chat.send_message.await_args.args[0]
        finally:
            await bot.http.aclose()
    run(check)


def test_confirmation_rejects_foreign_sender_and_ai_off():
    async def check(store):
        bot, manager = await prepare(store)
        try:
            reply = SimpleNamespace(from_user=SimpleNamespace(id=123), chat=SimpleNamespace(id=OWNER),
                                    reply_markup=K([[B("Haan", callback_data="rx:account")]]),
                                    edit_text=AsyncMock(), photo=(), reply_text=AsyncMock())
            req, ctx = update(message_text="haan")
            req.message.reply_to_message = reply
            req.effective_chat.id = OWNER
            ctx.bot = SimpleNamespace(id=999)
            with patch.object(FolderAssistant, "interpret", new=AsyncMock(return_value=response("other"))):
                await manager.guard(manager.on_text)(req, ctx)
            assert await manager.get_account("account") is not None
            reply.from_user.id = 999
            await manager.set_state(assistant_enabled=False)
            req, ctx = update(message_text="haan")
            req.message.reply_to_message = reply
            req.effective_chat.id = OWNER
            ctx.bot = SimpleNamespace(id=999)
            await manager.guard(manager.on_text)(req, ctx)
            assert await manager.get_account("account") is not None
        finally:
            await bot.http.aclose()
    run(check)


def test_reply_nahi_cancels_existing_confirmation():
    async def check(store):
        bot, manager = await prepare(store)
        try:
            reply = SimpleNamespace(from_user=SimpleNamespace(id=999), chat=SimpleNamespace(id=OWNER),
                                    reply_markup=K([[B("Haan", callback_data="rx:account"), B("Nahi", callback_data="accs")]]),
                                    edit_text=AsyncMock(), photo=(), reply_text=AsyncMock())
            req, ctx = update(message_text="nahi")
            req.message.reply_to_message = reply
            req.effective_chat.id = OWNER
            ctx.bot = SimpleNamespace(id=999)
            with patch.object(FolderAssistant, "interpret", new=AsyncMock()) as ai:
                await manager.guard(manager.on_text)(req, ctx)
                ai.assert_not_awaited()
            assert await manager.get_account("account") is not None
            reply.edit_text.assert_awaited_once()
        finally:
            await bot.http.aclose()
    run(check)


def test_confirmation_cannot_delete_another_users_account():
    async def check(store):
        bot, owner = await prepare(store)
        uid = OWNER + 1
        from megabot.manager import Manager
        member = Manager(bot, uid)
        try:
            await store.update_user(uid, authorized=True)
            await member.set_state(assistant_enabled=True, assistant_provider="gemini")
            reply = SimpleNamespace(from_user=SimpleNamespace(id=999), chat=SimpleNamespace(id=uid),
                                    reply_markup=K([[B("Haan", callback_data="rx:account")]]),
                                    edit_text=AsyncMock(), photo=(), reply_text=AsyncMock())
            req, ctx = update(owner=uid, message_text="haan")
            req.message.reply_to_message = reply
            req.effective_chat.id = uid
            ctx.bot = SimpleNamespace(id=999)
            await member.guard(member.on_text)(req, ctx)
            assert await owner.get_account("account") is not None
        finally:
            await bot.http.aclose()
    run(check)


def test_natural_account_selection_cannot_access_another_users_account():
    async def check(store):
        bot, owner = await prepare(store)
        uid = OWNER + 1
        from megabot.manager import Manager
        member = Manager(bot, uid)
        try:
            await store.update_user(uid, authorized=True)
            await member.set_state(assistant_enabled=True, assistant_provider="gemini")
            req, ctx = update(owner=uid, message_text="Test account select karo")
            with patch.object(FolderAssistant, "interpret", new=AsyncMock(return_value=command("select_account", "Test"))):
                await member.guard(member.on_text)(req, ctx)
            assert (await member.get_state()).get("active_account_id") is None
            assert await owner.get_account("account") is not None
        finally:
            await bot.http.aclose()
    run(check)


def test_reply_confirm_uses_existing_rename_preview_handler():
    async def check(store):
        bot, manager = await prepare(store)
        try:
            ident = "a" * 32
            reply = SimpleNamespace(from_user=SimpleNamespace(id=999), chat=SimpleNamespace(id=OWNER),
                                    reply_markup=K([[B("Confirm", callback_data=f"rp:c:{ident}")]]),
                                    edit_text=AsyncMock())
            req, ctx = update(message_text="confirm")
            req.message.reply_to_message = reply
            req.effective_chat.id = OWNER
            ctx.bot = SimpleNamespace(id=999)
            with patch.object(bot, "on_rename_review", new=AsyncMock()) as handler, \
                    patch.object(FolderAssistant, "interpret", new=AsyncMock()) as ai:
                await manager.guard(manager.on_text)(req, ctx)
                ai.assert_not_awaited()
                assert handler.await_args.args[0].callback_query.data == f"rp:c:{ident}"
        finally:
            await bot.http.aclose()
    run(check)


def test_real_structured_response_routes_a_folder_creation():
    async def check(store):
        bot, manager = await prepare(store)
        original = bot.http
        def transport(req):
            body = {"candidates": [{"finishReason": "STOP", "content": {"parts": [
                {"text": json.dumps(command("newfolder", "Music"))}]}}]}
            return httpx.Response(200, json=body)
        bot.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        try:
            req, ctx = update(message_text="Music naam ka folder banao")
            with patch.object(manager, "make_folder", new=AsyncMock(return_value="new")) as mkdir:
                await manager.guard(manager.on_text)(req, ctx)
                mkdir.assert_awaited_once()
                assert mkdir.await_args.args[1] == "Music"
        finally:
            await bot.http.aclose()
            await original.aclose()
    run(check)
