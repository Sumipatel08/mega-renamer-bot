from unittest.mock import AsyncMock

from telegram.constants import MessageLimit
from telegram.error import BadRequest

from megabot.bot import MegaRenamerBot
from megabot.manager import HELP, START_KB, Manager
from test_manager import OWNER, run, update


def test_manager_sends_full_menu_with_buttons_and_valid_photo_caption():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        try:
            manager = Manager(bot)
            req, ctx = update()

            async def send_photo(photo, *, caption, **kwargs):
                if len(caption.encode("utf-16-le")) // 2 > MessageLimit.CAPTION_LENGTH:
                    raise BadRequest("Message caption is too long")

            req.message.reply_photo = AsyncMock(side_effect=send_photo)
            await manager.guard(manager.cmd_start)(req, ctx)
            req.message.reply_photo.assert_awaited_once()
            assert len(req.message.reply_photo.await_args.kwargs["caption"].encode("utf-16-le")) // 2 <= MessageLimit.CAPTION_LENGTH
            req.message.reply_text.assert_awaited_once_with(HELP, parse_mode="Markdown", reply_markup=START_KB)
            assert len(HELP.encode("utf-16-le")) // 2 <= MessageLimit.MAX_TEXT_LENGTH
            assert "/queue" in HELP and "/accounts" in HELP
        finally:
            await bot.http.aclose()
    run(check)


def test_manager_remains_usable_when_telegram_cannot_fetch_photo():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        try:
            manager = Manager(bot)
            req, ctx = update()
            req.message.reply_photo = AsyncMock(side_effect=BadRequest("Failed to get HTTP URL content"))
            await manager.guard(manager.cmd_start)(req, ctx)
            req.message.reply_text.assert_awaited_once_with(HELP, parse_mode="Markdown", reply_markup=START_KB)
        finally:
            await bot.http.aclose()
    run(check)


def test_manager_remains_private_and_available_to_approved_users():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        try:
            uid = OWNER + 1
            manager = Manager(bot, uid)
            req, ctx = update(owner=uid)
            req.message.reply_photo = AsyncMock()
            await manager.guard(manager.cmd_start)(req, ctx)
            req.message.reply_photo.assert_not_awaited()
            assert "authorized private chat" in req.message.reply_text.await_args.args[0]
            await store.update_user(uid, authorized=True)
            req, ctx = update(owner=uid)
            req.message.reply_photo = AsyncMock()
            await manager.guard(manager.cmd_start)(req, ctx)
            req.message.reply_photo.assert_awaited_once()
            req.message.reply_text.assert_awaited_once_with(HELP, parse_mode="Markdown", reply_markup=START_KB)
            group, ctx = update(owner=uid, chat_type="group")
            group.message.reply_photo = AsyncMock()
            await manager.guard(manager.cmd_start)(group, ctx)
            group.message.reply_photo.assert_not_awaited()
        finally:
            await bot.http.aclose()
    run(check)
