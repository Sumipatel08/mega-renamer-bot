import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from telegram import Update
from telegram.ext import CallbackQueryHandler

from megabot.bot import MegaRenamerBot, build_application
from megabot.manager import Manager
from test_megabot_handlers import OWNER, run


def make_update(user, chat_type="private", action=None):
    query = None if action is None else SimpleNamespace(
        data=action, answer=AsyncMock(), edit_message_text=AsyncMock(),
        message=SimpleNamespace(photo=None, reply_text=AsyncMock()),
    )
    return SimpleNamespace(
        effective_user=SimpleNamespace(id=user),
        effective_chat=SimpleNamespace(type=chat_type, send_message=AsyncMock()),
        callback_query=query,
    )


def callbacks(markup):
    return [button.callback_data for row in markup.inline_keyboard for button in row]


def test_home_shows_owner_shortcuts_only_in_private_chat():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        bot.send = AsyncMock()
        try:
            owner = make_update(OWNER)
            await bot.start(owner, SimpleNamespace())
            text = bot.send.await_args.args[1]
            buttons = callbacks(bot.send.await_args.kwargs["reply_markup"])
            assert "cloud control center" in text and "/update" in text and "/rename" in text
            assert {"home:guide", "home:settings", "accs", "fo", "jobsettings"} <= set(buttons)
            assert len(text) < 4096
            other = make_update(123)
            await bot.start(other, SimpleNamespace())
            assert "/auth" not in bot.send.await_args.args[1]
            assert set(callbacks(bot.send.await_args.kwargs["reply_markup"])) == {"home:guide", "home:settings"}
            await store.update_user(123, authorized=True)
            await bot.start(other, SimpleNamespace())
            assert {"accs", "fo", "jobsettings"} <= set(callbacks(bot.send.await_args.kwargs["reply_markup"]))
            await bot.start(make_update(OWNER, "group"), SimpleNamespace())
            assert "accs" not in callbacks(bot.send.await_args.kwargs["reply_markup"])
        finally:
            await bot.http.aclose()
    run(check)


def test_settings_shortcut_requires_authorization_and_private_chat():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        try:
            denied = make_update(123, action="home:settings")
            await bot.on_home(denied, None)
            denied.callback_query.answer.assert_awaited_once_with("⛔ Not authorized", show_alert=True)
            denied.callback_query.edit_message_text.assert_not_awaited()
            group = make_update(OWNER, chat_type="group", action="home:settings")
            await bot.on_home(group, None)
            group.callback_query.answer.assert_awaited_once_with("Settings private chat mein kholein.", show_alert=True)
            await store.update_user(123, authorized=True, prefix="<hello>")
            allowed = make_update(123, action="home:settings")
            await bot.on_home(allowed, None)
            message = allowed.callback_query.edit_message_text.await_args.args[0]
            assert "&lt;hello&gt;" in message
            assert "home:overview" in callbacks(allowed.callback_query.edit_message_text.await_args.kwargs["reply_markup"])
            allowed.callback_query.data = "toggle:folders"
            await bot.on_toggle(allowed, None)
            assert (await store.get_user(123))["folders"] is True
            assert "home:overview" in callbacks(allowed.callback_query.edit_message_text.await_args.kwargs["reply_markup"])
        finally:
            await bot.http.aclose()
    run(check)


def test_guide_and_back_display_correct_copy_and_no_write():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        try:
            event = make_update(OWNER, action="home:guide")
            await bot.on_home(event, None)
            assert "/swap" in event.callback_query.edit_message_text.await_args.args[0]
            assert "Movie.mkv" in event.callback_query.edit_message_text.await_args.args[0]
            event.callback_query.data = "home:overview"
            await bot.on_home(event, None)
            assert "cloud control center" in event.callback_query.edit_message_text.await_args.args[0]
        finally:
            await bot.http.aclose()
    run(check)


def test_owner_accounts_shortcut_uses_existing_manager_guard():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        bot.manager = manager
        try:
            event = make_update(OWNER, action="accs")
            await manager.guard(manager.on_button)(event, None)
            event.callback_query.edit_message_text.assert_awaited_once()
            assert "/addaccount" in event.callback_query.edit_message_text.await_args.args[0]
            denied = make_update(123, action="accs")
            await manager.guard(manager.on_button)(denied, None)
            denied.callback_query.answer.assert_awaited_once_with("Authorized user's private chat only.", show_alert=True)
        finally:
            await bot.http.aclose()
    run(check)


def test_home_buttons_have_single_registered_handler():
    async def check(store):
        app = build_application("1234:synthetic", store, OWNER)
        try:
            for action in ("home:overview", "home:guide", "home:settings", "accs", "fo", "jobsettings", "toggle:folders"):
                event = Update.de_json({"update_id": 1, "callback_query": {"id": "test", "chat_instance": "private", "data": action, "from": {"id": OWNER, "is_bot": False, "first_name": "Owner"}, "message": {"message_id": 4, "date": 1, "chat": {"id": OWNER, "type": "private"}}}}, app.bot)
                assert len([handler for handler in app.handlers[0] if isinstance(handler, CallbackQueryHandler) and handler.check_update(event)]) == 1
        finally:
            await app.post_shutdown(app)
    run(check)
