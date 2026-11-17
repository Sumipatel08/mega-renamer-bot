# Unit-level tests for MegaRenamerBot handlers, new_name, run_rename, MegaClient.rename_many, real MEGA login + API
import asyncio
import os
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
load_dotenv(Path(__file__).resolve().parents[1] / ".env")
load_dotenv(Path(__file__).resolve().parents[2] / "frontend" / ".env")

from megabot import bot as botmod  # noqa: E402
from megabot.bot import MegaRenamerBot, new_name  # noqa: E402
from megabot.client import MegaClient, MegaError, Node, Tree  # noqa: E402
from megabot.store import Store  # noqa: E402

OWNER = 8712354210
P = "@FreeDish1 [TG]"
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")


def run(coro_fn):
    """Run an async test body with a fresh Store on an isolated DB (test_megabot_<rand>)."""
    async def main():
        name = f"test_megabot_{uuid.uuid4().hex[:8]}"
        cli = AsyncIOMotorClient(os.environ["MONGO_URL"])
        store = Store(cli[name])
        try:
            await coro_fn(store)
        finally:
            await cli.drop_database(name)
            cli.close()
    asyncio.run(main())


def mk_update(uid, text="", args=None, username="tester", reply_from=None, cb_data=None):
    sent = []
    chat = MagicMock()

    async def send_message(t, **kw):
        m = MagicMock()
        m.text = t
        m.edits = []

        async def edit_text(tt, **k):
            m.edits.append(tt)
        m.edit_text = edit_text
        sent.append(m)
        return m
    chat.send_message = send_message
    user = SimpleNamespace(id=uid, username=username, first_name="T", full_name="Test User")
    msg = MagicMock()
    msg.text = text
    msg.delete = AsyncMock()
    msg.reply_to_message = SimpleNamespace(from_user=SimpleNamespace(id=reply_from)) if reply_from else None
    tgbot = MagicMock()
    tgbot.send_message = AsyncMock()
    upd = MagicMock()
    upd.effective_chat = chat
    upd.effective_user = user
    upd.effective_message = msg
    upd.get_bot = MagicMock(return_value=tgbot)
    if cb_data:
        q = MagicMock()
        q.data = cb_data
        q.answer = AsyncMock()
        q.edit_message_text = AsyncMock()
        upd.callback_query = q
    ctx = SimpleNamespace(args=args or [], bot=tgbot, error=None)
    return upd, ctx, sent, tgbot


# ---------- new_name ----------
class TestNewName:
    def test_replace_keeps_ext(self):
        assert new_name("Movie.Hindi.720p.mkv", P, False) == "@FreeDish1 [TG].mkv"
        assert new_name("a.MP4", P, False) == "@FreeDish1 [TG].MP4"

    def test_folder_bare_prefix(self):
        assert new_name("Season.01.mkv", P, False, is_file=False) == P

    def test_already_renamed(self):
        assert new_name("@FreeDish1 [TG].mkv", P, False) is None
        assert new_name(P, P, False, is_file=False) is None

    def test_swap(self):
        assert new_name("Movie.mkv", P, True) == "@FreeDish1 [TG] Movie.mkv"
        assert new_name("Movie.mkv", "@Chan_", True) == "@Chan_Movie.mkv"
        assert new_name("@FreeDish1 [TG] x.mkv", P, True) is None

    def test_no_extension(self):
        assert new_name("README", P, False) == P
        assert new_name(".bashrc", P, False) == P


# ---------- auth / access ----------
class TestAccess:
    def test_unauthorized_prefix_denied_and_owner_notified(self):
        async def body(store):
            b = MegaRenamerBot(store, OWNER)
            upd, ctx, sent, tgbot = mk_update(123, "/prefix @X")
            await b.guard(b.prefix)(upd, ctx)
            assert "Access denied" in sent[0].text
            tgbot.send_message.assert_awaited()
            assert tgbot.send_message.call_args.args[0] == OWNER
            kb = tgbot.send_message.call_args.kwargs["reply_markup"]
            assert kb.inline_keyboard[0][0].callback_data == "auth:123"
            assert not (await store.get_user(123)).get("prefix")
        run(body)

    def test_owner_auth_then_user_can_use(self):
        async def body(store):
            b = MegaRenamerBot(store, OWNER)
            upd, ctx, sent, _ = mk_update(OWNER, "/auth 123", ["123"])
            await b.guard(b.auth, owner_only=True)(upd, ctx)
            assert "authorized" in sent[0].text
            assert (await store.get_user(123))["authorized"] is True
            upd, ctx, sent, _ = mk_update(123, "/prefix @FreeDish1 [TG]")
            await b.guard(b.prefix)(upd, ctx)
            assert sent[0].text == "✅ Prefix updated to: @FreeDish1 [TG]"
            assert (await store.get_user(123))["prefix"] == P
            upd, ctx, sent, _ = mk_update(123, "/settings")
            await b.guard(b.settings)(upd, ctx)
            assert "Settings" in sent[0].text and "@FreeDish1 [TG]" in sent[0].text
            # unauth
            upd, ctx, sent, _ = mk_update(OWNER, "/unauth 123", ["123"])
            await b.guard(b.unauth, owner_only=True)(upd, ctx)
            assert (await store.get_user(123))["authorized"] is False
            upd, ctx, sent, _ = mk_update(123, "/settings")
            await b.guard(b.settings)(upd, ctx)
            assert "Access denied" in sent[0].text
        run(body)

    def test_auth_by_reply(self):
        async def body(store):
            b = MegaRenamerBot(store, OWNER)
            upd, ctx, sent, _ = mk_update(OWNER, "/auth", [], reply_from=555)
            await b.auth(upd, ctx)
            assert (await store.get_user(555))["authorized"] is True
        run(body)

    def test_owner_only_commands_rejected_for_non_owner(self):
        async def body(store):
            b = MegaRenamerBot(store, OWNER)
            await store.update_user(123, authorized=True)
            for fn in (b.auth, b.unauth, b.users, b.stats):
                upd, ctx, sent, _ = mk_update(123, "/x 999", ["999"])
                await b.guard(fn, owner_only=True)(upd, ctx)
                assert "Only the owner" in sent[0].text
            assert await store.get_user(999) is None
        run(body)

    def test_users_and_stats_owner(self):
        async def body(store):
            b = MegaRenamerBot(store, OWNER)
            await store.update_user(42, authorized=True, username="bob")
            upd, ctx, sent, _ = mk_update(OWNER)
            await b.guard(b.users, owner_only=True)(upd, ctx)
            assert "Authorized users (1)" in sent[0].text and "42" in sent[0].text
            upd, ctx, sent, _ = mk_update(OWNER)
            await b.guard(b.stats, owner_only=True)(upd, ctx)
            assert "Authorized users: 1" in sent[0].text
        run(body)

    def test_toggle_callback_flips(self):
        async def body(store):
            b = MegaRenamerBot(store, OWNER)
            await store.update_user(7, authorized=True)
            upd, ctx, _, _ = mk_update(7, cb_data="toggle:folders")
            await b.on_toggle(upd, ctx)
            assert (await store.get_user(7))["folders"] is True
            await b.on_toggle(upd, ctx)
            assert (await store.get_user(7))["folders"] is False
            upd, ctx, _, _ = mk_update(7, cb_data="toggle:swap")
            await b.on_toggle(upd, ctx)
            assert (await store.get_user(7))["swap"] is True
            upd.callback_query.edit_message_text.assert_awaited()
            # unauthorized
            upd, ctx, _, _ = mk_update(8, cb_data="toggle:swap")
            await b.on_toggle(upd, ctx)
            assert upd.callback_query.answer.call_args.args[0].startswith("⛔")
        run(body)

    def test_toggle_command(self):
        async def body(store):
            b = MegaRenamerBot(store, OWNER)
            upd, ctx, sent, _ = mk_update(OWNER)
            await b.guard(b.toggle("folders", "📂 Folder Rename"))(upd, ctx)
            assert "Enabled" in sent[0].text
        run(body)

    def test_auth_button_owner_only(self):
        async def body(store):
            b = MegaRenamerBot(store, OWNER)
            upd, ctx, _, _ = mk_update(123, cb_data="auth:123")
            await b.on_auth_button(upd, ctx)
            assert await store.get_user(123) is None
            upd, ctx, _, _ = mk_update(OWNER, cb_data="auth:123")
            await b.on_auth_button(upd, ctx)
            assert (await store.get_user(123))["authorized"] is True
            upd.callback_query.edit_message_text.assert_awaited()
        run(body)


# ---------- run_rename with mocked MegaClient ----------
def fake_tree():
    t = Tree(root="R")
    t.add(Node("f1", "R", 0, "Movie.Hindi.720p.mkv", {"n": "Movie.Hindi.720p.mkv"}, [0] * 8, [0] * 4))
    t.add(Node("d1", "R", 1, "Season 1", {"n": "Season 1"}, [0] * 4, [0] * 4))
    t.add(Node("f2", "d1", 0, "E01.mp4", {"n": "E01.mp4"}, [0] * 8, [0] * 4))
    t.add(Node("d2", "d1", 1, "Extras", {"n": "Extras"}, [0] * 4, [0] * 4))
    t.add(Node("f3", "d2", 0, "@FreeDish1 [TG].srt", {"n": "@FreeDish1 [TG].srt"}, [0] * 8, [0] * 4))
    return t


class TestRunRename:
    def _client(self, tree, renamed, login_exc=None):
        inst = MagicMock()
        inst.login = AsyncMock(side_effect=login_exc)
        inst.fetch_tree = AsyncMock(return_value=tree)

        async def rename_many(items, on_progress=None):
            renamed.extend(items)
            return list(items), 0
        inst.rename_many = rename_many
        return inst

    def test_walk(self):
        b = MegaRenamerBot(None, OWNER)
        t = fake_tree()
        assert {n.h for n in b.walk(t, t.root, False)} == {"f1", "f2", "f3"}
        assert {n.h for n in b.walk(t, t.root, True)} == {"f1", "f2", "f3", "d1", "d2"}

    def test_rename_files_only_summary(self):
        async def body(store):
            b = MegaRenamerBot(store, OWNER)
            await store.update_user(OWNER, prefix=P)
            renamed = []
            with patch.object(botmod, "MegaClient", return_value=self._client(fake_tree(), renamed)):
                upd, ctx, sent, _ = mk_update(OWNER, "/rename", ["a@b.c", "pw"])
                await b.guard(b.rename)(upd, ctx)
            upd.effective_message.delete.assert_awaited()
            names = {n.h: nn for n, nn in renamed}
            assert names == {"f1": "@FreeDish1 [TG].mkv", "f2": "@FreeDish1 [TG].mp4"}
            final = sent[0].edits[-1]
            assert final.startswith("✅ Renamed 2 items")
            assert "Prefix: @FreeDish1 [TG]" in final and "Folder Rename: 🚫 Disabled" in final
            assert "Swap Mode: 🚫 Disabled" in final and "⏱️" in final
            assert (await store.stats())["renamed"] == 2
        run(body)

    def test_rename_with_folders(self):
        async def body(store):
            b = MegaRenamerBot(store, OWNER)
            await store.update_user(OWNER, prefix=P, folders=True)
            renamed = []
            with patch.object(botmod, "MegaClient", return_value=self._client(fake_tree(), renamed)):
                upd, ctx, sent, _ = mk_update(OWNER, "/rename", ["a@b.c", "pw"])
                await b.rename(upd, ctx)
            names = {n.h: nn for n, nn in renamed}
            assert names["d1"] == P and names["d2"] == P and len(names) == 4
            assert "Folder Rename: ✅ Enabled" in sent[0].edits[-1]
        run(body)

    def test_rename_megaerror(self):
        async def body(store):
            b = MegaRenamerBot(store, OWNER)
            await store.update_user(OWNER, prefix=P)
            with patch.object(botmod, "MegaClient", return_value=self._client(fake_tree(), [], MegaError(-9))):
                upd, ctx, sent, _ = mk_update(OWNER, "/rename", ["a@b.c", "pw"])
                await b.rename(upd, ctx)
            assert sent[0].edits[-1].startswith("❌ Not found / wrong email or password")
        run(body)

    def test_rename_no_prefix_and_usage(self):
        async def body(store):
            b = MegaRenamerBot(store, OWNER)
            upd, ctx, sent, _ = mk_update(OWNER, "/rename", ["a@b.c"])
            await b.rename(upd, ctx)
            assert "Usage" in sent[0].text
            upd, ctx, sent, _ = mk_update(OWNER, "/rename", ["a@b.c", "pw"])
            await b.rename(upd, ctx)
            assert "Set a prefix first" in sent[0].text
        run(body)

    def test_rename_unexpected_exception_leaves_status(self):
        """Non-MegaError (e.g. KeyError/ValueError from bad response) is not caught -> user never sees an error."""
        async def body(store):
            b = MegaRenamerBot(store, OWNER)
            await store.update_user(OWNER, prefix=P)
            with patch.object(botmod, "MegaClient", return_value=self._client(fake_tree(), [], KeyError("k"))):
                upd, ctx, sent, _ = mk_update(OWNER, "/rename", ["a@b.c", "pw"])
                with pytest.raises(KeyError):
                    await b.rename(upd, ctx)
            # status message stuck at "Logging in" — documented as a bug
            assert sent[0].edits == []
        run(body)

    def test_lock_prevents_concurrent(self):
        async def body(store):
            b = MegaRenamerBot(store, OWNER)
            await store.update_user(OWNER, prefix=P)
            gate = asyncio.Event()
            inst = self._client(fake_tree(), [])

            async def slow_login(*a):
                await gate.wait()
            inst.login = slow_login
            with patch.object(botmod, "MegaClient", return_value=inst):
                u1, c1, s1, _ = mk_update(OWNER, "/rename", ["a@b.c", "pw"])
                t1 = asyncio.create_task(b.rename(u1, c1))
                await asyncio.sleep(0.05)
                u2, c2, s2, _ = mk_update(OWNER, "/rename", ["a@b.c", "pw"])
                await b.rename(u2, c2)
                assert "already running" in s2[0].text
                gate.set()
                await t1
            assert s1[0].edits[-1].startswith("✅")
        run(body)

    def test_progress_edits(self):
        async def body(store):
            b = MegaRenamerBot(store, OWNER)
            await store.update_user(OWNER, prefix=P)
            inst = self._client(fake_tree(), [])

            async def rename_many(items, on_progress=None):
                await on_progress(1, 2)
                return list(items), 0
            inst.rename_many = rename_many
            with patch.object(botmod, "MegaClient", return_value=inst):
                upd, ctx, sent, _ = mk_update(OWNER, "/rename", ["a@b.c", "pw"])
                await b.rename(upd, ctx)
            edits = sent[0].edits
            assert any("Reading your cloud drive" in e for e in edits)
            assert any("0/2 items" in e for e in edits)
            assert any("50%" in e and "1/2 items" in e for e in edits)
        run(body)


# ---------- MegaClient.rename_many ----------
def mk_nodes(n):
    return [(Node(f"h{i}", "R", 0, f"f{i}.mkv", {"n": f"f{i}.mkv"}, [1] * 8, [1] * 4), f"new{i}.mkv") for i in range(n)]


class TestRenameMany:
    def test_batching_retry_and_failures(self):
        async def body():
            c = MegaClient(None, sid="x", master_key=[1, 2, 3, 4], user_handle="u")
            calls = []
            seen_retry = set()

            async def req(cmds, retries=6):
                calls.append(len(cmds))
                out = []
                for cmd in cmds:
                    h = cmd["n"]
                    if h == "h3" and h not in seen_retry:
                        seen_retry.add(h)
                        out.append(-3)
                    elif h == "h7":
                        out.append(-11)
                    else:
                        out.append(0)
                return out
            c.request = req
            prog = []

            async def on_progress(d, t):
                prog.append((d, t))
            items = mk_nodes(600)
            ok, failed = await c.rename_many(items, on_progress=on_progress)
            assert sorted(calls[:3], reverse=True) == [250, 250, 100]
            assert 1 in calls  # retry chunk for h3
            assert failed == 1 and len(ok) == 599
            assert len(prog) == 3 and prog[-1] == (600, 600)
            assert items[0][0].name == "new0.mkv"
        asyncio.run(body())

    def test_chunk_megaerror_counted_failed(self):
        async def body():
            c = MegaClient(None, sid="x", master_key=[1, 2, 3, 4], user_handle="u")

            async def req(cmds, retries=6):
                raise MegaError(-3)
            c.request = req
            ok, failed = await c.rename_many(mk_nodes(10))
            assert ok == [] and failed == 10
        asyncio.run(body())


# ---------- Real MEGA login (fake creds) ----------
def test_real_mega_login_fake_creds():
    async def body():
        import httpx
        async with httpx.AsyncClient(timeout=60) as http:
            with pytest.raises(MegaError) as ei:
                await MegaClient(http).login(f"test_{uuid.uuid4().hex[:8]}@example.com", "wrongpass")
            assert ei.value.code == -9
    asyncio.run(body())


# ---------- Public API ----------
class TestAPI:
    def test_status(self):
        r = requests.get(f"{BASE_URL}/api/status", timeout=20)
        assert r.status_code == 200 and r.json()["running"] is True

    def test_stats(self):
        d = requests.get(f"{BASE_URL}/api/stats", timeout=20).json()
        assert isinstance(d["authorized"], int)

    def test_commands(self):
        cmds = {c["command"] for c in requests.get(f"{BASE_URL}/api/commands", timeout=20).json()}
        assert {"auth", "unauth", "users", "stats", "prefix", "rename"} <= cmds
