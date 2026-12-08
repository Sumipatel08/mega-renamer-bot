from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from megabot.bot import MegaRenamerBot
from megabot.client import MegaError
from megabot.manager import Manager, MissingSession
from test_manager import update
from test_megabot_handlers import OWNER, run


def test_link_with_only_renamer_login_explains_manager_setup():
    async def check(store):
        saved = SimpleNamespace(sid="owner-session", master_key=[1, 2, 3, 4], user_handle="u")
        await store.save_session(OWNER, "owner@example.invalid", saved)
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        req, _ = update(message_text="https://mega.nz/file/ABCDEFGH#testkey")
        try:
            with patch.object(manager, "run", new=AsyncMock()) as call:
                assert not await manager.save_link(req, req.message.text)
                call.assert_not_awaited()
            msg = req.message.reply_text.return_value.edit_text.await_args.args[0]
            assert "/addaccount" in msg and "/login" in msg and "private chat" in msg
            assert "owner-session" not in msg
        finally:
            await bot.http.aclose()
    run(check)


def test_auto_selection_without_valid_sessions_explains_reconnect():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        req, _ = update(message_text="https://mega.nz/file/ABCDEFGH#testkey")
        try:
            await store.db.mega_accounts.insert_many([
                {"id": "one", "email": "one@example.invalid"},
                {"id": "two", "email": "two@example.invalid"},
            ])
            await manager.set_state(auto_switch=True)
            with patch.object(manager, "refresh_storage", new=AsyncMock(side_effect=[MissingSession(), MegaError(-15)])) as refresh, \
                    patch.object(manager, "run", new=AsyncMock()) as call:
                assert not await manager.save_link(req, req.message.text)
                assert refresh.await_count == 2
                call.assert_not_awaited()
            msg = req.message.reply_text.return_value.edit_text.await_args.args[0]
            assert "/accounts" in msg and "/addaccount" in msg and "private chat" in msg
        finally:
            await bot.http.aclose()
    run(check)


@pytest.mark.parametrize("space, expected", [
    ({"one": -100, "two": -2, "three": -50}, "two"),
    ({"one": -2, "two": 0, "three": 12}, "three"),
])
def test_auto_selection_chooses_maximum_free_space_even_when_over_quota(space, expected):
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        try:
            await store.db.mega_accounts.insert_many([
                {"id": key, "email": f"{key}@example.invalid"} for key in space
            ])
            await manager.set_state(auto_switch=True)

            async def storage(account):
                return {"total": 100, "used": 100 - space[account["id"]]}

            with patch.object(manager, "refresh_storage", new=storage):
                chosen = await manager.pick_account_for()
            assert chosen["id"] == expected
        finally:
            await bot.http.aclose()
    run(check)


def test_auto_selection_stops_on_rate_limit():
    async def check(store):
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        try:
            await store.db.mega_accounts.insert_many([
                {"id": "one", "email": "one@example.invalid"},
                {"id": "two", "email": "two@example.invalid"},
            ])
            await manager.set_state(auto_switch=True)
            with patch.object(manager, "refresh_storage", new=AsyncMock(side_effect=MegaError(-4))) as refresh:
                with pytest.raises(MegaError) as exc:
                    await manager.pick_account_for()
                assert exc.value.code == -4
                refresh.assert_awaited_once()
        finally:
            await bot.http.aclose()
    run(check)


@pytest.mark.parametrize("mode", ["shared", "different", "corrupt_manager", "owner_fallback"])
def test_session_expiry_only_clears_the_session_used(mode):
    async def check(store):
        email = "owner@example.invalid"
        owner = SimpleNamespace(sid="owner-sid", master_key=[1, 2, 3, 4], user_handle="u")
        manager_session = SimpleNamespace(sid="other-sid" if mode == "different" else "owner-sid", master_key=[1, 2, 3, 4], user_handle="u")
        await store.save_session(OWNER, email, owner)
        account = {"id": "one", "email": email}
        if mode == "corrupt_manager":
            account["session"] = "invalid-encrypted-value"
        elif mode != "owner_fallback":
            account["session"] = store.encode_session(manager_session)
        await store.db.mega_accounts.insert_one(dict(account))
        bot = MegaRenamerBot(store, OWNER)
        bot.authenticate = AsyncMock()
        manager = Manager(bot)
        try:
            def expired(_mega):
                raise MegaError(-15)

            with pytest.raises(MegaError) as exc:
                await manager.run(account, expired)
            assert exc.value.code == -15
            assert "session" not in await store.db.mega_accounts.find_one({"id": "one"})
            saved_owner = await store.get_user(OWNER)
            if mode == "different":
                assert store.decode_session(saved_owner)["sid"] == "owner-sid"
            else:
                assert not store.decode_session(saved_owner)
            bot.authenticate.assert_not_awaited()
        finally:
            await bot.http.aclose()
    run(check)


def test_expired_shared_session_can_be_reconnected_explicitly():
    async def check(store):
        email = "owner@example.invalid"
        old = SimpleNamespace(sid="old", master_key=[1, 2, 3, 4], user_handle="u")
        new = SimpleNamespace(sid="new", master_key=[1, 2, 3, 4], user_handle="u")
        await store.save_session(OWNER, email, old)
        account = {"id": "one", "email": email, "session": store.encode_session(old)}
        await store.db.mega_accounts.insert_one(dict(account))
        bot = MegaRenamerBot(store, OWNER)
        manager = Manager(bot)
        try:
            def expired(_mega):
                raise MegaError(-15)

            with pytest.raises(MegaError):
                await manager.run(account, expired)

            async def authenticate(_tg, args, *, save):
                await save(args[0], new)
                return new

            bot.authenticate = AsyncMock(side_effect=authenticate)
            req, ctx = update(args=[email, "synthetic-password"])
            await manager.guard(manager.cmd_addaccount)(req, ctx)
            bot.authenticate.assert_awaited_once()
            reconnected = await store.db.mega_accounts.find_one({"id": "one"})
            assert store.decode_session(reconnected)["sid"] == "new"
        finally:
            await bot.http.aclose()
    run(check)
