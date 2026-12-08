import asyncio
import importlib
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from cryptography.fernet import Fernet


@pytest.fixture
def server_module(monkeypatch):
    monkeypatch.setenv("MONGO_URL", "mongodb://127.0.0.1:27017")
    monkeypatch.setenv("DB_NAME", "startup_test")
    monkeypatch.setenv("SESSION_SECRET", Fernet.generate_key().decode())
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1234:synthetic")
    monkeypatch.setenv("RUN_BOT", "true")
    server = importlib.import_module("server")
    server.state.update(running=False, username=None, started_at=None, error=None)
    monkeypatch.setattr(server, "poller_lock", lambda token: nullcontext())
    monkeypatch.setattr(server, "owner_from_env", lambda: 123)
    monkeypatch.setattr(server.store, "log", AsyncMock())
    yield server
    server.client.close()


def fake_application(initialize=None):
    return SimpleNamespace(
        initialize=initialize or AsyncMock(), post_init=AsyncMock(), start=AsyncMock(),
        updater=SimpleNamespace(running=True, start_polling=AsyncMock(), stop=AsyncMock()),
        bot=SimpleNamespace(get_me=AsyncMock(return_value=SimpleNamespace(username="test_bot"))),
        running=True, stop=AsyncMock(), shutdown=AsyncMock(), post_shutdown=AsyncMock(),
    )


def test_required_startup_runs_one_poller_and_stops_it(server_module, monkeypatch):
    server = server_module
    app = fake_application()
    monkeypatch.setenv("BOT_STARTUP_REQUIRED", "true")
    monkeypatch.setattr(server, "build_application", lambda *args: app)

    async def check():
        async with server.start_bot():
            assert server.state["running"] is True
            assert server.state["username"] == "test_bot"
            app.updater.start_polling.assert_awaited_once_with(drop_pending_updates=True)
        assert server.state["running"] is False
        app.updater.stop.assert_awaited_once()
        app.shutdown.assert_awaited_once()

    asyncio.run(check())


@pytest.mark.parametrize("required", [True, False])
def test_startup_failure_respects_required_flag(server_module, monkeypatch, required):
    server = server_module
    app = fake_application(AsyncMock(side_effect=RuntimeError("synthetic failure")))
    monkeypatch.setenv("BOT_STARTUP_REQUIRED", str(required).lower())
    monkeypatch.setattr(server, "build_application", lambda *args: app)

    async def check():
        async with server.start_bot():
            assert not required
            assert server.state["running"] is False
            assert server.state["error"] == "RuntimeError"

    if required:
        with pytest.raises(RuntimeError, match="synthetic failure"):
            asyncio.run(check())
    else:
        asyncio.run(check())
    app.shutdown.assert_awaited_once()


@pytest.mark.parametrize("setting", ["missing_token", "disabled"])
def test_required_startup_rejects_missing_or_disabled_bot(server_module, monkeypatch, setting):
    server = server_module
    monkeypatch.setenv("BOT_STARTUP_REQUIRED", "true")
    if setting == "missing_token":
        monkeypatch.delenv("TELEGRAM_BOT_TOKEN")
    else:
        monkeypatch.setenv("RUN_BOT", "false")

    async def check():
        async with server.start_bot():
            pytest.fail("Required bot must not silently remain offline")

    with pytest.raises(RuntimeError):
        asyncio.run(check())


def test_optional_disabled_bot_still_serves_dashboard(server_module, monkeypatch):
    server = server_module
    monkeypatch.delenv("BOT_STARTUP_REQUIRED", raising=False)
    monkeypatch.setenv("RUN_BOT", "false")

    async def check():
        async with server.start_bot():
            assert server.state["running"] is False
            assert server.state["error"] == "RUN_BOT disabled"

    asyncio.run(check())
