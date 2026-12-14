import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from cryptography.fernet import Fernet
from telegram import Update
from telegram.ext import CallbackQueryHandler

from megabot.bot import MegaRenamerBot, build_application
from megabot.client import MegaError
from megabot.credentials import CredentialConflict, CredentialUnavailable, CredentialVault
from megabot.manager import Manager
from megabot import manager_service as ms, temporary_mail
from megabot.store import Store
from test_manager import update
from test_megabot_handlers import OWNER, run

EMAIL = "synthetic@example.invalid"
PASSWORD = "synthetic<&-password"


def callback(user=OWNER, chat_type="private", data=""):
    query = SimpleNamespace(data=data, answer=AsyncMock(), edit_message_text=AsyncMock(),
                            message=SimpleNamespace(reply_text=AsyncMock(), photo=None))
    req, ctx = update(owner=user, chat_type=chat_type)
    req.callback_query = query
    return req, ctx


def test_vault_encrypts_identity_and_password_and_survives_reconstruction():
    async def check(store):
        await store.ensure_indexes()
        secret = Fernet.generate_key().decode()
        vault = CredentialVault(Store(store.db, secret))
        await vault.save(EMAIL, PASSWORD, state="verified", overwrite=False)
        raw = await vault.collection.find_one({})
        assert EMAIL not in json.dumps(raw) and PASSWORD not in json.dumps(raw)
        assert vault.decrypt(raw["email_ciphertext"]) == EMAIL
        assert vault.decrypt(raw["password_ciphertext"]) == PASSWORD
        wrong_key = CredentialVault(Store(store.db, Fernet.generate_key().decode()))
        with pytest.raises(CredentialUnavailable):
            wrong_key.decrypt(raw["password_ciphertext"])
        restored = CredentialVault(Store(store.db, secret))
        assert restored.decrypt(raw["password_ciphertext"]) == PASSWORD
        assert await vault.save(EMAIL.upper(), PASSWORD, state="signup_unconfirmed", overwrite=False) is False
        with pytest.raises(CredentialConflict):
            await vault.save(EMAIL, "different", state="signup_unconfirmed", overwrite=False)
        assert vault.decrypt((await vault.collection.find_one({}))["password_ciphertext"]) == PASSWORD
    run(check)


def test_credentials_are_private_owner_only_and_escape_message():
    async def check(store):
        await store.ensure_indexes()
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        try:
            await manager.vault.save(EMAIL, PASSWORD, state="verified", overwrite=True)
            req, ctx = update()
            await manager.guard(manager.cmd_credentials)(req, ctx)
            listing = req.effective_chat.send_message.await_args
            assert PASSWORD not in str(listing)
            button = listing.kwargs["reply_markup"].inline_keyboard[0][0]
            assert PASSWORD not in button.callback_data and EMAIL not in button.callback_data
            for user, chat in ((OWNER + 1, "private"), (OWNER, "group")):
                denied, ctx = callback(user, chat, button.callback_data)
                await manager.guard(manager.on_credential_button)(denied, ctx)
                denied.callback_query.message.reply_text.assert_not_awaited()
                denied.callback_query.answer.assert_awaited_once_with("Authorized user's private chat only.", show_alert=True)
            allowed, ctx = callback(data=button.callback_data)
            await manager.guard(manager.on_credential_button)(allowed, ctx)
            sent = allowed.callback_query.message.reply_text.await_args
            assert "synthetic&lt;&amp;-password" in sent.args[0]
            assert EMAIL in sent.args[0] and sent.kwargs["parse_mode"] == "HTML"
            assert "Telegram bot chat" in sent.args[0]
            assert await store.db.bot_logs.count_documents({}) == 0
        finally:
            await bot.http.aclose()
    run(check)


def test_explicit_save_deletes_input_and_marks_unverified():
    async def check(store):
        await store.ensure_indexes()
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        try:
            await store.db.mega_accounts.insert_one({"id": "one", "email": EMAIL, "label": "One"})
            req, ctx = update(args=[EMAIL, PASSWORD])
            await manager.guard(manager.cmd_savecredentials)(req, ctx)
            req.message.delete.assert_awaited_once()
            record = await manager.vault.collection.find_one({})
            assert record["state"] == "unverified" and manager.vault.decrypt(record["password_ciphertext"]) == PASSWORD
            assert "verify nahi" in req.effective_chat.send_message.await_args.args[0]
            text, _ = await manager.accounts_view()
            assert PASSWORD not in text
            assert PASSWORD not in str(await store.db.mega_accounts.find_one({"id": "one"}))
            denied, ctx = update(owner=OWNER + 1, chat_type="group", args=[EMAIL, "other"])
            await manager.guard(manager.cmd_savecredentials)(denied, ctx)
            denied.message.delete.assert_awaited_once()
            assert manager.vault.decrypt((await manager.vault.collection.find_one({}))["password_ciphertext"]) == PASSWORD
        finally:
            await bot.http.aclose()
    run(check)


def test_addaccount_saves_verified_password_without_storing_2fa():
    async def check(store):
        await store.ensure_indexes()
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        session = SimpleNamespace(sid="synthetic-session", master_key=[1, 2, 3, 4], user_handle="u")
        async def authenticate(uid, args, *, save):
            assert args == [EMAIL, PASSWORD, "123456"]
            await save(args[0], session)
            return session
        try:
            req, ctx = update(args=[EMAIL, PASSWORD, "123456"])
            with patch.object(bot, "authenticate", new=authenticate):
                await manager.guard(manager.cmd_addaccount)(req, ctx)
            req.message.delete.assert_awaited_once()
            doc = await manager.vault.collection.find_one({})
            assert doc["state"] == "verified" and manager.vault.decrypt(doc["password_ciphertext"]) == PASSWORD
            assert "123456" not in json.dumps(doc)
            assert PASSWORD not in str(await store.db.mega_accounts.find_one({"email": EMAIL}))
        finally:
            await bot.http.aclose()
    run(check)


def test_reused_session_does_not_overwrite_saved_password_or_login():
    async def check(store):
        await store.ensure_indexes()
        session = SimpleNamespace(sid="saved", master_key=[1, 2, 3, 4], user_handle="u")
        await store.db.mega_accounts.insert_one({"id": "one", "email": EMAIL, "session": store.encode_session(session)})
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        bot.authenticate = AsyncMock()
        try:
            await manager.vault.save(EMAIL, PASSWORD, state="verified", overwrite=True)
            req, ctx = update(args=[EMAIL, "different"])
            await manager.guard(manager.cmd_addaccount)(req, ctx)
            bot.authenticate.assert_not_awaited()
            doc = await manager.vault.collection.find_one({})
            assert manager.vault.decrypt(doc["password_ciphertext"]) == PASSWORD and doc["state"] == "verified"
            assert "nahi badle" in req.effective_chat.send_message.await_args.args[0]
        finally:
            await bot.http.aclose()
    run(check)


def test_signup_is_saved_before_request_and_retained_on_failure_without_retry():
    async def check(store):
        await store.ensure_indexes()
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        try:
            req, ctx = update(args=[EMAIL, PASSWORD])
            async def fail_after_check(*args):
                doc = await manager.vault.collection.find_one({})
                assert doc["state"] == "signup_unconfirmed"
                assert manager.vault.decrypt(doc["password_ciphertext"]) == PASSWORD
                raise MegaError(-4)
            signup = AsyncMock(side_effect=fail_after_check)
            with patch.object(ms, "begin_signup", new=signup):
                await manager.guard(manager.cmd_newaccount)(req, ctx)
                await manager.guard(manager.cmd_newaccount)(req, ctx)
            signup.assert_awaited_once()
            assert await store.db.mega_accounts.count_documents({}) == 0
            assert await manager.vault.collection.count_documents({}) == 1
        finally:
            manager.clear_signup()
            await bot.http.aclose()
    run(check)


def test_signup_does_not_start_if_credentials_cannot_be_saved():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        try:
            req, ctx = update(args=[EMAIL, PASSWORD])
            signup = AsyncMock()
            with patch.object(CredentialVault, "save", new=AsyncMock(side_effect=RuntimeError("storage unavailable"))), \
                    patch.object(ms, "begin_signup", new=signup):
                await manager.guard(manager.cmd_newaccount)(req, ctx)
            signup.assert_not_awaited()
            assert "signup start nahi kiya" in req.effective_chat.send_message.await_args.args[0]
        finally:
            await bot.http.aclose()
    run(check)


def test_cancelled_auto_signup_keeps_saved_credentials():
    async def check(store):
        await store.ensure_indexes()
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        req, _ = update(message_text="https://mega.nz/folder/ABCDEFGH#key")
        async def cancel_after_signup(*args):
            manager.auto_cancel.set()
            raise asyncio.CancelledError
        try:
            with patch("megabot.manager.secrets.token_urlsafe", return_value=PASSWORD), \
                    patch.object(temporary_mail, "create_inbox", new=AsyncMock(return_value=temporary_mail.Inbox(EMAIL, "token", "a" * 24))), \
                    patch.object(ms, "begin_signup", new=cancel_after_signup):
                assert not await manager.auto_folder(req, req.message.text, "Channel", {"root": True, "folders": True, "files": True})
            doc = await manager.vault.collection.find_one({})
            assert doc["state"] == "signup_unconfirmed"
            assert manager.vault.decrypt(doc["password_ciphertext"]) == PASSWORD
            assert await store.db.mega_accounts.count_documents({}) == 0
        finally:
            await bot.http.aclose()
    run(check)


def test_auto_signup_saves_before_network_and_after_success():
    async def check(store):
        await store.ensure_indexes()
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        session = SimpleNamespace(sid="new", master_key=[1, 2, 3, 4], user_handle="u")
        async def signup(*args):
            doc = await manager.vault.collection.find_one({})
            assert doc["state"] == "signup_unconfirmed" and manager.vault.decrypt(doc["password_ciphertext"]) == PASSWORD
        async def authenticate(uid, args, save):
            await save(args[0], session)
            return session
        req, _ = update(message_text="https://mega.nz/folder/ABCDEFGH#key")
        try:
            with patch("megabot.manager.secrets.token_urlsafe", return_value=PASSWORD), \
                    patch.object(temporary_mail, "create_inbox", new=AsyncMock(return_value=temporary_mail.Inbox(EMAIL, "token", "a" * 24))), \
                    patch.object(temporary_mail, "wait_for_confirmation", new=AsyncMock(return_value="code")), \
                    patch.object(ms, "begin_signup", new=signup), patch.object(ms, "confirm_signup", new=AsyncMock()), \
                    patch.object(ms, "ensure_signup_keys", new=AsyncMock()), patch.object(bot, "authenticate", new=authenticate), \
                    patch.object(manager, "save_link", new=AsyncMock(return_value=True)):
                assert await manager.auto_folder(req, req.message.text, "Channel", {"root": True, "folders": True, "files": True})
            doc = await manager.vault.collection.find_one({})
            assert doc["state"] == "verified" and manager.vault.decrypt(doc["password_ciphertext"]) == PASSWORD
            assert PASSWORD not in str(await store.db.mega_accounts.find_one({"email": EMAIL}))
        finally:
            await bot.http.aclose()
    run(check)


def test_credential_delete_requires_confirmation_and_account_delete_clears_vault():
    async def check(store):
        await store.ensure_indexes()
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        try:
            await store.db.mega_accounts.insert_one({"id": "one", "email": EMAIL, "label": "One"})
            await manager.vault.save(EMAIL, PASSWORD, state="verified", overwrite=True)
            doc = await manager.vault.collection.find_one({})
            req, ctx = callback(data=f"cred:r:{doc['_id']}")
            await manager.guard(manager.on_credential_button)(req, ctx)
            assert await manager.vault.collection.count_documents({}) == 1
            req.callback_query.data = f"cred:d:{doc['_id']}"
            await manager.guard(manager.on_credential_button)(req, ctx)
            assert await manager.vault.collection.count_documents({}) == 0
            await manager.vault.save(EMAIL, PASSWORD, state="verified", overwrite=True)
            req, ctx = callback(data="rx:one")
            await manager.guard(manager.on_button)(req, ctx)
            assert await manager.vault.collection.count_documents({}) == 0
            assert await store.db.mega_accounts.count_documents({}) == 0
        finally:
            await bot.http.aclose()
    run(check)


def test_credential_pagination_and_callback_routes():
    async def check(store):
        await store.ensure_indexes()
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        app = build_application("1234:synthetic", store, OWNER)
        try:
            for index in range(10):
                await manager.vault.save(f"test{index}@example.invalid", f"password{index}", state="unverified", overwrite=True)
            text, keyboard = await manager.credential_list()
            assert "1/2" in text and any(button.callback_data == "cred:p:1" for row in keyboard.inline_keyboard for button in row)
            text, keyboard = await manager.credential_list(1)
            assert "2/2" in text and any(button.callback_data == "cred:p:0" for row in keyboard.inline_keyboard for button in row)
            doc = await manager.vault.collection.find_one({})
            for data in (f"cred:v:{doc['_id']}", f"cred:r:{doc['_id']}", f"cred:d:{doc['_id']}", "cred:p:1"):
                event = Update.de_json({"update_id": 1, "callback_query": {"id": "test", "chat_instance": "private", "data": data, "from": {"id": OWNER, "is_bot": False, "first_name": "Owner"}, "message": {"message_id": 4, "date": 1, "chat": {"id": OWNER, "type": "private"}}}}, app.bot)
                assert len([handler for handler in app.handlers[0] if isinstance(handler, CallbackQueryHandler) and handler.check_update(event)]) == 1
        finally:
            await bot.http.aclose()
            await app.post_shutdown(app)
    run(check)
