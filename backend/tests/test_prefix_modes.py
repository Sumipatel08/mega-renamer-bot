from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from telegram import Update
from telegram.ext import CallbackQueryHandler

from megabot.bot import MegaRenamerBot, build_application, keep_old_names, new_name
from megabot.client import Node, Tree
from megabot.manager import Manager
from megabot import manager_service as ms
from test_manager import update
from test_megabot_handlers import OWNER, run


def test_original_filename_rules_are_preserved_for_existing_rename():
    assert new_name("Movie.Hindi.720p.mkv", "Channel", False) == "Channel.mkv"
    assert new_name("Movie.mkv", "Channel", True) == "Channel Movie.mkv"
    assert new_name(".hidden", "Channel", False) == "Channel"
    assert new_name("Season.02", "Channel", False, is_file=False) == "Channel"


def test_legacy_swap_preference_uses_only_prefix_until_user_changes_it():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        tree = Tree(root="drive")
        tree.add(Node("file", "drive", 0, "Movie.mkv", {"n": "Movie.mkv"}, [], []))
        client = SimpleNamespace(user_handle='u', fetch_tree=AsyncMock(return_value=tree), rename_many=AsyncMock(return_value=([], 0)))
        status = SimpleNamespace(edit_text=AsyncMock())
        bot.send = AsyncMock(return_value=status)
        req, ctx = update()
        req.effective_user.username = "test"
        try:
            await store.update_user(OWNER, prefix="Channel", swap=True, email="synthetic@example.invalid")
            user = await store.get_user(OWNER)
            assert keep_old_names(user) is False
            await bot.run_rename(req, ctx, user, req.effective_user, get_client=AsyncMock(return_value=client))
            from megabot.rename_review import RenameReview
            doc = await store.db.rename_reviews.find_one({"user_id": OWNER})
            assert (await RenameReview(bot).rows(doc))[0]['new'] == 'Channel.mkv'
            client.rename_many.assert_not_awaited()
            await bot.toggle("swap", "Swap")(req, ctx)
            assert keep_old_names(await store.get_user(OWNER)) is True
            await bot.toggle("swap", "Swap")(req, ctx)
            assert keep_old_names(await store.get_user(OWNER)) is False
        finally:
            await bot.http.aclose()
    run(check)


def test_import_mode_defaults_to_prefix_only_and_resets_legacy_preference():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        try:
            assert await manager.keep_original_names() is False
            await manager.set_state(job_keep_original=True)
            assert await manager.keep_original_names() is False
            denied, ctx = update(owner=OWNER + 1)
            denied.callback_query = SimpleNamespace(data="jobname:toggle", answer=AsyncMock(), edit_message_text=AsyncMock())
            await manager.guard(manager.on_job_name_mode)(denied, ctx)
            assert await manager.keep_original_names() is False
            denied.callback_query.answer.assert_awaited_once_with("Authorized user's private chat only.", show_alert=True)
            group, ctx = update(owner=OWNER, chat_type="group")
            group.callback_query = SimpleNamespace(data="jobname:toggle", answer=AsyncMock(), edit_message_text=AsyncMock())
            await manager.guard(manager.on_job_name_mode)(group, ctx)
            assert await manager.keep_original_names() is False
            req, ctx = update()
            req.callback_query = SimpleNamespace(data="jobname:toggle", answer=AsyncMock(), edit_message_text=AsyncMock())
            await manager.guard(manager.on_job_name_mode)(req, ctx)
            assert await Manager(bot).keep_original_names() is True
            assert "Prefix + purana" in req.callback_query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard[-1][0].text
            await manager.guard(manager.on_job_name_mode)(req, ctx)
            assert await manager.keep_original_names() is False
            await manager.set_state(job_keep_original="invalid")
            assert await manager.keep_original_names() is False
        finally:
            await bot.http.aclose()
    run(check)


@pytest.mark.parametrize("initial", [False, True])
def test_newjob_snapshots_name_mode_for_the_pending_job(initial):
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        try:
            await store.update_user(OWNER, prefix="Channel")
            await manager.set_state(job_keep_original=initial, job_name_mode_version=1)
            req, ctx = update()
            await manager.guard(manager.cmd_newjob)(req, ctx)
            assert manager.folder_job.get("keep_old", True) is initial
            await manager.set_state(job_keep_original=not initial, job_name_mode_version=1)
            manager.folder_job["url"] = "https://mega.nz/folder/ABCDEFGH#key"
            account = {"id": "account", "email": "test@example.invalid"}
            with patch.object(manager, "save_link", new=AsyncMock()) as save:
                await manager.finish_folder_job(req, account)
                assert save.await_args.kwargs.get("job_keep_old", True) is initial
        finally:
            manager.clear_folder_job()
            await bot.http.aclose()
    run(check)


@pytest.mark.parametrize("keep_old, expected", [(False, {"root": "Channel", "sub": "Channel", "file": "Channel.mkv"}), (True, {"root": "Channel Movie", "sub": "Channel Season", "file": "Channel episode.mkv"})])
def test_new_folder_job_uses_the_selected_name_mode(keep_old, expected):
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        tree = Tree(root="drive")
        tree.add(Node("root", "drive", 1, "Movie", {"n": "Movie"}, [], []))
        tree.add(Node("sub", "root", 1, "Season", {"n": "Season"}, [], []))
        tree.add(Node("file", "sub", 0, "episode.mkv", {"n": "episode.mkv"}, [], []))
        client = SimpleNamespace(fetch_tree=AsyncMock(return_value=tree), rename_many=AsyncMock())
        async def rename(items):
            assert {node.h: name for node, name in items} == expected
            return items, 0
        client.rename_many.side_effect = rename
        account = {"id": "one", "label": "One", "email": "one@example.invalid"}
        async def operation(acc, fn, *args):
            if fn == ms.public_folder_nodes:
                return [{"h": "root", "t": 1}, {"h": "sub", "t": 1}, {"h": "file", "t": 0}]
            if fn == ms.import_folder_link:
                return "root"
            raise AssertionError(fn)
        req, _ = update()
        try:
            with patch.object(manager, "run", new=operation), \
                    patch.object(manager, "account_client", new=AsyncMock(return_value=client)), \
                    patch.object(manager, "refresh_storage", new=AsyncMock(return_value={"used": 0, "total": 1000})), \
                    patch.object(manager, "get_share_link", new=AsyncMock(return_value="https://mega.nz/folder/NEW#key")), \
                    patch.object(ms, "folder_info", return_value={"name": "Movie", "size": 10, "files": 1, "folders": 2}):
                assert await manager.save_link(req, "https://mega.nz/folder/ABCDEFGH#key", account=account,
                                               job_prefix="Channel", job_scope="all", job_keep_old=keep_old)
            client.rename_many.assert_awaited_once()
        finally:
            await bot.http.aclose()
    run(check)


@pytest.mark.parametrize("keep_old, expected", [(False, "Channel"), (True, "Channel <Old & Name>")])
def test_saveprefix_respects_mode_and_escapes_telegram_output(keep_old, expected):
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        account = {"id": "one", "label": "<Owner>", "email": "one@example.invalid"}
        calls = []
        async def operation(acc, fn, *args):
            if fn == ms.public_folder_nodes:
                return [{"h": "root", "t": 1}]
            if fn == ms.import_folder_link:
                return "root"
            if fn == ms.rename:
                calls.append(args)
                return None
            raise AssertionError(fn)
        req, _ = update()
        try:
            await manager.set_state(prefix="Channel", job_keep_original=keep_old, job_name_mode_version=1)
            with patch.object(manager, "run", new=operation), \
                    patch.object(manager, "refresh_storage", new=AsyncMock(return_value={"used": 0, "total": 1000})), \
                    patch.object(manager, "get_share_link", new=AsyncMock(return_value="https://mega.nz/folder/NEW#key")), \
                    patch.object(ms, "folder_info", return_value={"name": "<Old & Name>", "size": 10, "files": 0, "folders": 1}):
                assert await manager.save_link(req, "https://mega.nz/folder/ABCDEFGH#key", account=account)
            assert calls == [("root", expected)]
            kwargs = req.message.reply_text.return_value.edit_text.await_args.kwargs
            message = req.message.reply_text.return_value.edit_text.await_args.args[0]
            assert kwargs["parse_mode"] == "HTML" and "<blockquote>" in message
            assert "&lt;Old &amp; Name&gt;" in message and "&lt;Owner&gt;" in message
        finally:
            await bot.http.aclose()
    run(check)


def test_automatic_folder_receives_name_mode_at_job_start():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        try:
            await store.update_user(OWNER, prefix="Channel")
            await manager.set_state(auto_create=True, job_keep_original=False)
            req, ctx = update(message_text="https://mega.nz/folder/ABCDEFGH#key")
            with patch.object(manager, "auto_folder", new=AsyncMock(return_value=True)) as auto:
                await manager.guard(manager.on_text)(req, ctx)
            assert auto.await_args.kwargs["keep_old"] is False
        finally:
            await bot.http.aclose()
    run(check)


def test_name_mode_callback_has_single_registered_handler():
    async def check(store):
        app = build_application("1234:synthetic", store, OWNER)
        try:
            event = Update.de_json({"update_id": 1, "callback_query": {"id": "test", "chat_instance": "private", "data": "jobname:toggle", "from": {"id": OWNER, "is_bot": False, "first_name": "Owner"}, "message": {"message_id": 4, "date": 1, "chat": {"id": OWNER, "type": "private"}}}}, app.bot)
            assert len([handler for handler in app.handlers[0] if isinstance(handler, CallbackQueryHandler) and handler.check_update(event)]) == 1
        finally:
            await app.post_shutdown(app)
    run(check)


def test_prefix_confirmation_uses_bold_quote_and_escapes_user_input():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        bot.send = AsyncMock()
        try:
            req, ctx = update(message_text="/prefix <New & Bold>")
            await bot.prefix(req, ctx)
            message = bot.send.await_args.args[1]
            assert "<b>" in message and "<blockquote>" in message
            assert "&lt;New &amp; Bold&gt;" in message
            assert (await store.get_user(OWNER))["prefix"] == "<New & Bold>"
        finally:
            await bot.http.aclose()
    run(check)


def test_auto_folder_passes_only_prefix_mode_to_the_copy():
    from megabot import temporary_mail

    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        saved = SimpleNamespace(sid="new-session", master_key=[1, 2, 3, 4], user_handle="u")
        async def authenticate(_uid, args, save):
            await save(args[0], saved)
            return saved
        req, _ = update(message_text="https://mega.nz/folder/ABCDEFGH#key")
        try:
            with patch.object(temporary_mail, "create_inbox", new=AsyncMock(return_value=temporary_mail.Inbox("synthetic@example.invalid", "token", "a" * 24))), \
                    patch.object(temporary_mail, "wait_for_confirmation", new=AsyncMock(return_value="code")), \
                    patch.object(ms, "begin_signup", new=AsyncMock()), \
                    patch.object(ms, "confirm_signup", new=AsyncMock()), \
                    patch.object(ms, "ensure_signup_keys", new=AsyncMock()), \
                    patch.object(bot, "authenticate", new=authenticate), \
                    patch.object(manager, "save_link", new=AsyncMock(return_value=True)) as save:
                assert await manager.auto_folder(req, req.message.text, "Channel", {"root": True, "folders": True, "files": True}, keep_old=False)
                assert save.await_args.kwargs["job_keep_old"] is False
        finally:
            await bot.http.aclose()
    run(check)


def test_saveprefix_escapes_special_characters_in_bold_quote():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        req, ctx = update(args=["<New&Name>"])
        try:
            await manager.cmd_saveprefix(req, ctx)
            message = req.message.reply_text.await_args.args[0]
            assert "&lt;New&amp;Name&gt;" in message and "<blockquote>" in message
            assert req.message.reply_text.await_args.kwargs["parse_mode"] == "HTML"
            assert (await manager.get_state())["prefix"] == "<New&Name>"
        finally:
            await bot.http.aclose()
    run(check)
