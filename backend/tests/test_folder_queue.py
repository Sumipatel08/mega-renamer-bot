import asyncio
from unittest.mock import AsyncMock, patch

from megabot.bot import MegaRenamerBot
from megabot.manager import Manager
from test_manager import OWNER, run, update


FIRST = "https://mega.nz/folder/ABCDEFGH#secret-one"
SECOND = "https://mega.nz/folder/IJKLMNOP#secret-two"


def test_restart_pauses_uncertain_job_and_resumes_only_pending_links():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        await store.update_user(OWNER, prefix="Channel")
        await manager.set_state(auto_create=True)
        entered = asyncio.Event()

        async def interrupted(*args, **kwargs):
            entered.set()
            await asyncio.Future()

        try:
            req, ctx = update(message_text=f"{FIRST} {SECOND}")
            with patch.object(manager, "auto_folder", new=interrupted):
                task = asyncio.create_task(manager.guard(manager.on_text)(req, ctx))
                await asyncio.wait_for(entered.wait(), 3)
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
            docs = await store.db.folder_queue.find().sort("index", 1).to_list(10)
            assert [doc["state"] for doc in docs] == ["running", "queued"]
            assert FIRST not in str(docs) and SECOND not in str(docs)
            restarted = Manager(bot)
            status, status_ctx = update()
            await restarted.guard(restarted.cmd_queue)(status, status_ctx)
            status_text = status.effective_chat.send_message.call_args.args[0]
            assert "ABCDEFGH" in status_text and "IJKLMNOP" in status_text
            assert "secret-one" not in status_text and "secret-two" not in status_text
            cmd, ctx = update(args=["resume"])
            with patch.object(restarted, "auto_folder", new=AsyncMock(return_value=True)) as auto:
                await restarted.guard(restarted.cmd_queue)(cmd, ctx)
                auto.assert_not_awaited()
                assert "uncertain" in cmd.effective_chat.send_message.call_args.args[0]
                cmd, ctx = update(args=["resolve", docs[0]["_id"]])
                await restarted.guard(restarted.cmd_queue)(cmd, ctx)
                cmd, ctx = update(args=["resume"])
                await restarted.guard(restarted.cmd_queue)(cmd, ctx)
                auto.assert_awaited_once()
                assert auto.await_args.args[1] == SECOND
            docs = await store.db.folder_queue.find().sort("index", 1).to_list(10)
            assert [doc["state"] for doc in docs] == ["resolved", "done"]
            assert all("url_enc" not in doc for doc in docs)
        finally:
            await bot.http.aclose()
    run(check)


def test_saved_pending_jobs_stay_private_and_do_not_replay_duplicate_delivery():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        other = Manager(bot, OWNER + 1)
        try:
            await store.update_user(OWNER, prefix="Channel")
            await store.update_user(OWNER + 1, authorized=True, prefix="Other")
            await manager.set_state(auto_create=True)
            req, ctx = update(message_text=FIRST)
            req.effective_chat.id = OWNER
            req.effective_message.message_id = 123
            with patch.object(manager, "auto_folder", new=AsyncMock(return_value=True)) as auto:
                await manager.guard(manager.on_text)(req, ctx)
                req2, ctx2 = update(message_text=FIRST)
                req2.effective_chat.id = OWNER
                req2.effective_message.message_id = 123
                await manager.guard(manager.on_text)(req2, ctx2)
                auto.assert_awaited_once()
            assert await store.db.folder_queue.count_documents({}) == 1
            await other.set_state(auto_create=True)
            req, ctx = update(owner=OWNER + 1, args=["resume"])
            with patch.object(other, "auto_folder", new=AsyncMock()) as auto:
                await other.guard(other.cmd_queue)(req, ctx)
                auto.assert_not_awaited()
                assert "pending" in req.effective_chat.send_message.call_args.args[0]
        finally:
            await bot.http.aclose()
    run(check)


def test_pending_waiter_survives_restart_and_failed_job_does_not_repeat():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        entered, release = asyncio.Event(), asyncio.Event()
        try:
            await store.update_user(OWNER, prefix="Channel")
            await manager.set_state(auto_create=True)

            async def fail(*args, **kwargs):
                entered.set()
                await release.wait()
                await manager.set_state(auto_create=False)
                return False

            one, c1 = update(message_text=FIRST)
            two, c2 = update(message_text=SECOND)
            with patch.object(manager, "auto_folder", new=fail):
                first = asyncio.create_task(manager.guard(manager.on_text)(one, c1))
                await asyncio.wait_for(entered.wait(), 3)
                second = asyncio.create_task(manager.guard(manager.on_text)(two, c2))
                for _ in range(1000):
                    if await store.db.folder_queue.count_documents({"state": "queued"}):
                        break
                    await asyncio.sleep(.001)
                release.set()
                await asyncio.wait_for(asyncio.gather(first, second), 3)
            docs = await store.db.folder_queue.find().sort("created_at", 1).to_list(10)
            assert [doc["state"] for doc in docs] == ["uncertain", "queued"]
            new = Manager(bot)
            req, ctx = update(args=["resume"])
            with patch.object(new, "auto_folder", new=AsyncMock()) as auto:
                await new.guard(new.cmd_queue)(req, ctx)
                auto.assert_not_awaited()
        finally:
            release.set()
            await bot.http.aclose()
    run(check)


def test_restart_keeps_pending_links_in_order_and_denies_other_users():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        old = Manager(bot)
        other = Manager(bot, OWNER + 1)
        try:
            await store.update_user(OWNER, prefix="Channel")
            await store.update_user(OWNER + 1, authorized=True)
            await old.set_state(auto_create=True)
            req, _ = update(message_text=FIRST)
            ids = await old.folder_queue.enqueue(req, [(0, FIRST)])
            foreign, ctx = update(owner=OWNER + 1, args=["resolve", ids[0]])
            await other.guard(other.cmd_queue)(foreign, ctx)
            foreign, ctx = update(owner=OWNER + 1, args=["discard", ids[0]])
            await other.guard(other.cmd_queue)(foreign, ctx)
            assert (await store.db.folder_queue.find_one({"_id": ids[0]}))["state"] == "queued"
            new = Manager(bot)
            req, ctx = update(message_text=SECOND)
            with patch.object(new, "auto_folder", new=AsyncMock(return_value=True)) as auto:
                await new.guard(new.on_text)(req, ctx)
                auto.assert_not_awaited()
                req, ctx = update(args=["resume"])
                await new.guard(new.cmd_queue)(req, ctx)
                assert [call.args[1] for call in auto.await_args_list] == [FIRST, SECOND]
        finally:
            await bot.http.aclose()
    run(check)


def test_uncertain_claim_acknowledgement_never_starts_or_replays_job():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        try:
            await store.update_user(OWNER, prefix="Channel")
            await manager.set_state(auto_create=True)
            req, ctx = update(message_text=FIRST)
            real_claim = manager.folder_queue.claim

            async def lost_ack(item_id):
                await real_claim(item_id)
                raise ConnectionError("synthetic lost acknowledgement")

            with patch.object(manager.folder_queue, "claim", new=lost_ack), \
                    patch.object(manager, "auto_folder", new=AsyncMock()) as auto:
                await manager.guard(manager.on_text)(req, ctx)
                auto.assert_not_awaited()
            assert (await store.db.folder_queue.find_one({}))["state"] == "running"
            req, ctx = update(args=["resume"])
            with patch.object(manager, "auto_folder", new=AsyncMock()) as auto:
                await manager.guard(manager.cmd_queue)(req, ctx)
                auto.assert_not_awaited()
                assert "uncertain" in req.effective_chat.send_message.call_args.args[0]
        finally:
            await bot.http.aclose()
    run(check)


def test_discard_removes_only_the_users_pending_link():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        try:
            req, _ = update(message_text=FIRST)
            ids = await manager.folder_queue.enqueue(req, [(0, FIRST)])
            req, ctx = update(args=["discard", ids[0]])
            await manager.guard(manager.cmd_queue)(req, ctx)
            doc = await store.db.folder_queue.find_one({"_id": ids[0]})
            assert doc["state"] == "discarded" and "url_enc" not in doc
        finally:
            await bot.http.aclose()
    run(check)
