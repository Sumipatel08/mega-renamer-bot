import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from telegram.ext import CallbackQueryHandler, CommandHandler, MessageHandler

from megabot import manager_service as ms, temporary_mail
from megabot.bot import MegaRenamerBot
from megabot.credentials import CredentialVault
from megabot.manager import Manager, attach_manager
from test_credentials import callback
from test_manager import update
from test_megabot_handlers import OWNER, run

FIRST, SECOND = 11101, 11102
URL = "https://mega.nz/folder/ABCDEFGH#key"


def setup(bot):
    handlers = []
    attach_manager(SimpleNamespace(add_handler=handlers.append), bot)
    commands = {name: h.callback for h in handlers if isinstance(h, CommandHandler) for name in h.commands}
    text_handler = next(h.callback for h in handlers if type(h) is MessageHandler)
    credentials = next(h.callback for h in handlers if isinstance(h, CallbackQueryHandler) and h.pattern.pattern.startswith("^cred:"))
    return commands, text_handler, credentials


def test_approved_users_have_independent_auto_modes_and_jobs():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        commands, text_handler, _ = setup(bot)
        try:
            await store.update_user(FIRST, authorized=True, prefix="First")
            await store.update_user(SECOND, authorized=True, prefix="Second")
            first, first_ctx = update(owner=FIRST, args=["on"])
            await commands["autocreate"](first, first_ctx)
            one = bot.managers[FIRST]
            assert (await one.get_state())["auto_create"] is True
            second, second_ctx = update(owner=SECOND, args=["off"])
            await commands["autocreate"](second, second_ctx)
            two = bot.managers[SECOND]
            assert (await two.get_state())["auto_create"] is False
            assert (await bot.manager.get_state()).get("auto_create") is None
            event, ctx = update(owner=FIRST, message_text=URL)
            with patch.object(one, "auto_folder", new=AsyncMock(return_value=True)) as auto:
                await text_handler(event, ctx)
            assert auto.await_args.args[2] == "First"
            assert auto.await_args.kwargs["keep_old"] is False
            assert not two.folder_job and not bot.manager.folder_job
            denied, ctx = update(owner=FIRST, chat_type="group", args=["off"])
            await commands["autocreate"](denied, ctx)
            denied.message.reply_text.assert_awaited_once()
            assert (await one.get_state())["auto_create"] is True
            await store.update_user(FIRST, authorized=False)
            denied, ctx = update(owner=FIRST, args=["off"])
            await commands["autocreate"](denied, ctx)
            denied.message.reply_text.assert_awaited_once()
            assert (await one.get_state())["auto_create"] is True
        finally:
            await bot.http.aclose()
    run(check)


def test_accounts_and_credentials_are_isolated_even_for_forged_callbacks():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        commands, _, credentials = setup(bot)
        try:
            await store.ensure_indexes()
            await store.update_user(FIRST, authorized=True)
            await store.update_user(SECOND, authorized=True)
            for user in (FIRST, SECOND):
                req, ctx = update(owner=user)
                await commands["credentials"](req, ctx)
            one, two = bot.managers[FIRST], bot.managers[SECOND]
            for manager, email, password in ((bot.manager, "owner@example.invalid", "owner-password"),
                                             (one, "first@example.invalid", "first-password"),
                                             (two, "second@example.invalid", "second-password")):
                await manager.save_account(email, None)
                await manager.vault.save(email, password, state="unverified", overwrite=True)
            first_doc = await one.vault.collection.find_one({})
            owner_doc = await bot.manager.vault.collection.find_one({})
            owner_account = await bot.manager.db.mega_accounts.find_one({})
            assert await one.db.mega_accounts.count_documents({}) == 1
            assert await two.db.mega_accounts.count_documents({}) == 1
            assert await store.db.mega_accounts.count_documents({}) == 1
            for foreign in (first_doc, owner_doc):
                event, ctx = callback(user=SECOND, data=f"cred:v:{foreign['_id']}")
                await credentials(event, ctx)
                message = event.callback_query.message.reply_text.await_args.args[0]
                assert "available nahi" in message
                assert "password" not in message
            forged, ctx = callback(user=SECOND, data=f"rx:{owner_account['id']}")
            await two.guard(two.on_button)(forged, ctx)
            assert await bot.manager.db.mega_accounts.find_one({"id": owner_account["id"]})
            assert await bot.manager.vault.get(owner_doc["_id"])
            own = await two.vault.collection.find_one({})
            event, ctx = callback(user=SECOND, data=f"cred:v:{own['_id']}")
            await credentials(event, ctx)
            assert "second-password" in event.callback_query.message.reply_text.await_args.args[0]
            owner_event, ctx = callback(data=f"cred:v:{owner_doc['_id']}")
            await credentials(owner_event, ctx)
            assert "owner-password" in owner_event.callback_query.message.reply_text.await_args.args[0]
        finally:
            await bot.http.aclose()
    run(check)


def test_approved_user_auto_signup_saves_in_their_account_and_vault():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot, FIRST)
        await store.update_user(FIRST, authorized=True)
        await store.ensure_manager_indexes(manager.db)
        session = SimpleNamespace(sid="new", master_key=[1, 2, 3, 4], user_handle="u")
        async def authenticate(uid, args, save):
            assert uid == FIRST
            await save(args[0], session)
            return session
        req, _ = update(owner=FIRST, message_text=URL)
        try:
            with patch("megabot.manager.secrets.token_urlsafe", return_value="generated-password"), \
                    patch.object(temporary_mail, "create_inbox", new=AsyncMock(return_value=temporary_mail.Inbox("first@example.invalid", "token", "a" * 24))), \
                    patch.object(temporary_mail, "wait_for_confirmation", new=AsyncMock(return_value="code")), \
                    patch.object(ms, "begin_signup", new=AsyncMock()), patch.object(ms, "confirm_signup", new=AsyncMock()), \
                    patch.object(ms, "ensure_signup_keys", new=AsyncMock()), patch.object(bot, "authenticate", new=authenticate), \
                    patch.object(manager, "save_link", new=AsyncMock(return_value=True)):
                assert await manager.auto_folder(req, URL, "First", {"root": True, "folders": True, "files": True}, keep_old=False)
            doc = await manager.vault.collection.find_one({})
            assert doc["state"] == "verified"
            assert manager.vault.decrypt(doc["password_ciphertext"]) == "generated-password"
            assert await manager.db.mega_accounts.count_documents({}) == 1
            assert await store.db.mega_accounts.count_documents({}) == 0
            assert await store.db.manager_credentials.count_documents({}) == 0
        finally:
            await bot.http.aclose()
    run(check)


def test_signup_cooldown_is_shared_and_updater_waits_for_all_users():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        commands, _, _ = setup(bot)
        await store.update_user(FIRST, authorized=True)
        req, ctx = update(owner=FIRST, args=["on"])
        try:
            await commands["autocreate"](req, ctx)
            member = bot.managers[FIRST]
            member.signup_after = 1_000_000_000_000
            assert bot.manager.signup_after == member.signup_after
            owner_req, owner_ctx = update(args=["one@example.invalid", "password"])
            with patch.object(ms, "begin_signup", new=AsyncMock()) as signup:
                await bot.manager.guard(bot.manager.cmd_newaccount)(owner_req, owner_ctx)
            signup.assert_not_awaited()
            member.pending_signup = ("pending@example.invalid", "password")
            assert bot.updater.busy()
            member.pending_signup = None
            assert not bot.updater.busy()
        finally:
            await bot.http.aclose()
    run(check)


def test_simultaneous_users_cannot_both_start_signup():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        owner = Manager(bot)
        member = Manager(bot, FIRST)
        await store.update_user(FIRST, authorized=True)
        await store.ensure_manager_indexes(member.db)
        member.indexes_ready = True
        ready = asyncio.Event()
        arrived = 0

        async def simultaneous_save(*args, **kwargs):
            nonlocal arrived
            arrived += 1
            if arrived == 2:
                ready.set()
            await asyncio.wait_for(ready.wait(), 2)
            return True

        first, first_ctx = update(args=["owner@example.invalid", "password"])
        second, second_ctx = update(owner=FIRST, args=["member@example.invalid", "password"])
        try:
            with patch.object(CredentialVault, "save", new=simultaneous_save), \
                    patch.object(ms, "begin_signup", new=AsyncMock()) as signup:
                await asyncio.gather(owner.guard(owner.cmd_newaccount)(first, first_ctx),
                                     member.guard(member.cmd_newaccount)(second, second_ctx))
            signup.assert_awaited_once()
            assert sum(bool(m.pending_signup) for m in (owner, member)) == 1
            replies = [str(call.args[0]) for req in (first, second)
                       for call in req.effective_chat.send_message.await_args_list]
            assert any("Wait two minutes" in text for text in replies)
        finally:
            owner.clear_signup()
            member.clear_signup()
            await bot.http.aclose()
    run(check)
