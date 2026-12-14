import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from megabot.bot import MegaRenamerBot
from megabot.manager import Manager
from megabot.updater import now_ms


def make_bot():
    collection = SimpleNamespace(update_one=AsyncMock(return_value=SimpleNamespace(matched_count=1)), find_one=AsyncMock())
    store = SimpleNamespace(db=SimpleNamespace(bot_updater=collection), get_user=AsyncMock(return_value={}))
    bot = MegaRenamerBot(store, 10)
    bot.send = AsyncMock()
    return bot, collection


def test_setup_diagnostics_only_owner_private_and_no_host_claims(monkeypatch):
    bot, collection = make_bot()
    ctx = SimpleNamespace(args=[])
    async def check():
        monkeypatch.setenv('MEGABOT_UPDATER_ENABLED', 'false')
        await bot.guard(bot.updater.setup, owner_only=True)(update(user=11), ctx)
        collection.find_one.assert_not_awaited()
        bot.send = AsyncMock()
        await bot.guard(bot.updater.setup, owner_only=True)(update(), ctx)
        text = bot.send.await_args.args[1]
        assert 'Disabled' in text and 'Not checked' in text and 'install_updater.py' in text
        collection.find_one.assert_not_awaited()
        monkeypatch.setenv('MEGABOT_UPDATER_ENABLED', 'true')
        collection.find_one.return_value = {'heartbeat_ms': now_ms(), 'state': 'idle'}
        await bot.guard(bot.updater.setup, owner_only=True)(update(), ctx)
        text = bot.send.await_args.args[1]
        assert 'Online' in text and 'git branch --show-current' in text
        assert bot.send.await_args.kwargs['reply_markup'].inline_keyboard[0][0].callback_data == 'upsetup:check'
        denied = update(user=11)
        denied.callback_query = SimpleNamespace(answer=AsyncMock())
        await bot.updater.setup_callback(denied, ctx)
        denied.callback_query.answer.assert_awaited_once_with('Owner ki private chat only.', show_alert=True)
        group = update(chat_type='group')
        group.callback_query = SimpleNamespace(answer=AsyncMock())
        await bot.updater.setup_callback(group, ctx)
        group.callback_query.answer.assert_awaited_once_with('Owner ki private chat only.', show_alert=True)
        collection.find_one.return_value = {'heartbeat_ms': 0}
        await bot.updater.setup(update(), ctx)
        assert 'Offline' in bot.send.await_args.args[1]
        collection.find_one.side_effect = RuntimeError('synthetic error')
        await bot.updater.setup(update(), ctx)
        assert 'Database check failed' in bot.send.await_args.args[1]
        await bot.http.aclose()
    asyncio.run(check())


def update(user=10, chat_type="private"):
    return SimpleNamespace(effective_user=SimpleNamespace(id=user), effective_chat=SimpleNamespace(type=chat_type, send_message=AsyncMock()), effective_message=SimpleNamespace(delete=AsyncMock(), text="/update"), callback_query=None)


def test_only_owner_in_private_chat_can_queue(monkeypatch):
    monkeypatch.setenv("MEGABOT_UPDATER_ENABLED", "true")
    bot, collection = make_bot()
    ctx = SimpleNamespace(args=[])

    async def check():
        await bot.guard(bot.updater.request, owner_only=True)(update(user=11), ctx)
        await bot.guard(bot.updater.request, owner_only=True)(update(chat_type="group"), ctx)
        collection.update_one.assert_not_awaited()
        await bot.guard(bot.updater.request, owner_only=True)(update(), ctx)
        collection.update_one.assert_awaited_once()
        assert bot.updater.maintenance
        assert collection.update_one.await_args.args[0]["requires_manual_repair"] == {"$ne": True}
        await bot.http.aclose()

    asyncio.run(check())


def test_pending_and_active_work_blocks_update(monkeypatch):
    monkeypatch.setenv("MEGABOT_UPDATER_ENABLED", "true")
    bot, collection = make_bot()
    bot.manager = SimpleNamespace(lock=asyncio.Lock(), auto_waiting=0, pending_signup=("x",), folder_job=None)

    async def check():
        await bot.updater.request(update(), SimpleNamespace(args=[]))
        collection.update_one.assert_not_awaited()
        assert not bot.updater.maintenance
        bot.manager.pending_signup = None
        async with bot.manager.lock:
            await bot.updater.request(update(), SimpleNamespace(args=[]))
        collection.update_one.assert_not_awaited()
        await bot.http.aclose()

    asyncio.run(check())


def test_updater_waits_for_queue_persistence():
    bot, collection = make_bot()

    async def check():
        bot.manager = SimpleNamespace(lock=asyncio.Lock(), auto_waiting=0, queue_saving=1,
                                      pending_signup=None, folder_job=None)
        assert bot.updater.busy()
        await bot.http.aclose()
    asyncio.run(check())


def test_simultaneous_requests_queue_once(monkeypatch):
    monkeypatch.setenv("MEGABOT_UPDATER_ENABLED", "true")
    bot, collection = make_bot()

    async def slow_update(*args, **kwargs):
        await asyncio.sleep(0.01)
        return SimpleNamespace(matched_count=1)

    collection.update_one.side_effect = slow_update

    async def check():
        await asyncio.gather(bot.updater.request(update(), SimpleNamespace(args=[])), bot.updater.request(update(), SimpleNamespace(args=[])))
        collection.update_one.assert_awaited_once()
        assert bot.updater.maintenance
        await bot.http.aclose()

    asyncio.run(check())


def test_manager_and_renamer_cannot_start_during_update(monkeypatch):
    bot, _ = make_bot()
    bot.updater.maintenance = True
    manager = Manager(bot)
    bot.manager = manager
    handler = AsyncMock()
    message = update()
    ctx = SimpleNamespace(args=[])

    async def check():
        await manager.guard(handler)(message, ctx)
        handler.assert_not_awaited()
        await bot.rename(message, ctx)
        bot.store.get_user.assert_not_awaited()
        await bot.http.aclose()

    asyncio.run(check())


def test_uncertain_request_remains_paused_until_reconciled(monkeypatch):
    monkeypatch.setenv("MEGABOT_UPDATER_ENABLED", "true")
    bot, collection = make_bot()
    collection.update_one.side_effect = RuntimeError("connection lost")
    application = SimpleNamespace(bot=SimpleNamespace(send_message=AsyncMock()))

    async def check():
        await bot.updater.request(update(), SimpleNamespace(args=[]))
        assert bot.updater.maintenance
        request_id = bot.updater.request_id
        collection.find_one.return_value = {"_id": "compose-updater", "state": "finished", "request_id": "older", "notified": True}
        await bot.updater.reconcile(application)
        assert bot.updater.maintenance
        collection.find_one.return_value = {"_id": "compose-updater", "state": "running", "request_id": request_id}
        await bot.updater.reconcile(application)
        assert bot.updater.maintenance
        collection.find_one.return_value = {"_id": "compose-updater", "state": "finished", "request_id": request_id, "result": "updated", "notified": True}
        await bot.updater.reconcile(application)
        assert not bot.updater.maintenance
        await bot.http.aclose()

    asyncio.run(check())


def test_update_result_is_reported_after_restart(monkeypatch):
    bot, collection = make_bot()
    collection.find_one.return_value = {"_id": "compose-updater", "state": "finished", "request_id": "abc", "result": "updated", "notified": False}
    application = SimpleNamespace(bot=SimpleNamespace(send_message=AsyncMock()))

    async def check():
        await bot.updater.reconcile(application)
        application.bot.send_message.assert_awaited_once()
        assert application.bot.send_message.await_args.args[0] == 10
        collection.update_one.assert_awaited_once()
        await bot.http.aclose()

    asyncio.run(check())


def test_offline_or_blocked_updater_releases_maintenance(monkeypatch):
    monkeypatch.setenv("MEGABOT_UPDATER_ENABLED", "true")
    bot, collection = make_bot()
    collection.update_one.return_value = SimpleNamespace(matched_count=0)

    async def check():
        await bot.updater.request(update(), SimpleNamespace(args=[]))
        assert not bot.updater.maintenance
        assert bot.updater.request_id is None
        await bot.http.aclose()

    asyncio.run(check())


def test_pending_update_is_restored_on_startup(monkeypatch):
    monkeypatch.setenv("MEGABOT_UPDATER_ENABLED", "true")
    bot, collection = make_bot()
    collection.find_one.return_value = {"_id": "compose-updater", "state": "running", "request_id": "abc"}
    application = SimpleNamespace(bot=SimpleNamespace(send_message=AsyncMock()))

    async def check():
        await bot.updater.resume(application)
        assert bot.updater.maintenance
        assert bot.updater.request_id == "abc"
        await bot.updater.stop()
        await bot.http.aclose()

    asyncio.run(check())



def test_failed_deployment_stays_paused_until_repair_is_acknowledged():
    bot, collection = make_bot()
    application = SimpleNamespace(bot=SimpleNamespace(send_message=AsyncMock()))
    doc = {"_id": "compose-updater", "state": "finished", "request_id": "abc", "result": "deploy", "notified": True, "requires_manual_repair": True}
    collection.find_one.return_value = doc

    async def check():
        await bot.updater.reconcile(application)
        assert bot.updater.maintenance
        doc["requires_manual_repair"] = False
        await bot.updater.reconcile(application)
        assert not bot.updater.maintenance
        await bot.http.aclose()

    asyncio.run(check())
