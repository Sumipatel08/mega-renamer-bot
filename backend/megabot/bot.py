import html
import logging
import re
import time

import httpx
from telegram import BotCommand, Update
from telegram.constants import ParseMode
from telegram.ext import Application, CommandHandler, ContextTypes

from .client import MegaClient, MegaError

log = logging.getLogger("megabot")
OLD_TAGS = re.compile(r"^(?:(?:@\w+|\[[^\]]*\]|\([^)]*\)|\{[^}]*\})[\s._\-]*)+")
ON, OFF = "✅ Enabled", "🚫 Disabled"

HELP = """<b>Mega Renamer</b>

1️⃣ /prefix <code>@YourChannel [TG]</code> — set your prefix
2️⃣ /rename <code>email password</code> — rename everything in your MEGA

⚙️ /folder — toggle folder rename
🔁 /swap — toggle swap mode (replace old @tags/[tags] with your prefix)
📋 /settings — show current settings"""


def new_name(name, prefix, swap):
    base = OLD_TAGS.sub("", name) if swap else name
    if not base or base.startswith(prefix):
        return None
    sep = "" if prefix[-1] in " ._-" else " "
    result = f"{prefix}{sep}{base}"
    return result if result != name else None


def summary(user):
    return (
        f"🔤 Prefix: {html.escape(user.get('prefix') or 'Not set')}\n"
        f"📂 Folder Rename: {ON if user.get('folders') else OFF}\n"
        f"🔁 Swap Mode: {ON if user.get('swap') else OFF}"
    )


class MegaRenamerBot:
    def __init__(self, store):
        self.store = store
        self.http = httpx.AsyncClient(limits=httpx.Limits(max_connections=20), timeout=90)

    async def send(self, update, text):
        return await update.effective_chat.send_message(text, parse_mode=ParseMode.HTML)

    async def user(self, update):
        return await self.store.get_user(update.effective_user.id) or {}

    async def start(self, update: Update, ctx):
        await self.send(update, HELP)

    async def prefix(self, update: Update, ctx):
        text = update.effective_message.text.split(None, 1)
        if len(text) < 2 or not text[1].strip():
            await self.send(update, "Usage: /prefix <code>@YourChannel [TG]</code>")
            return
        value = text[1].strip()
        await self.store.update_user(update.effective_user.id, prefix=value)
        await self.send(update, f"✅ Prefix updated to: {html.escape(value)}")

    def toggle(self, field, label):
        async def handler(update: Update, ctx):
            u = await self.user(update)
            val = not u.get(field)
            await self.store.update_user(update.effective_user.id, **{field: val})
            await self.send(update, f"{label}: {ON if val else OFF}")
        return handler

    async def settings(self, update: Update, ctx):
        await self.send(update, summary(await self.user(update)))

    async def rename(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        try:
            await update.effective_message.delete()
        except Exception:
            pass
        if len(ctx.args) < 2:
            await self.send(update, "Usage: /rename <code>email password [2fa]</code>")
            return
        u = await self.user(update)
        prefix = u.get("prefix")
        if not prefix:
            await self.send(update, "❌ Set a prefix first: /prefix <code>@YourChannel [TG]</code>")
            return
        tg = update.effective_user
        status = await self.send(update, "⚡ Logging in & renaming…")
        t0 = time.perf_counter()
        client = MegaClient(self.http)
        try:
            await client.login(ctx.args[0], ctx.args[1], ctx.args[2] if len(ctx.args) > 2 else None)
            tree = await client.fetch_tree()
            nodes = list(self.walk(tree, tree.root, bool(u.get("folders"))))
            items = [(n, nn) for n in nodes if (nn := new_name(n.name, prefix, bool(u.get("swap"))))]
            ok, failed = await client.rename_many(items) if items else ([], 0)
        except MegaError as e:
            await status.edit_text(f"❌ {e}")
            await self.store.log("WARN", f"tg:{tg.id} rename failed ({e})")
            return
        dt = time.perf_counter() - t0
        await self.store.add_job({
            "tg_id": tg.id, "username": tg.username or tg.first_name, "mode": "prefix", "args": prefix,
            "folder": "/", "total": len(items), "ok": len(ok), "failed": failed, "duration": round(dt, 2),
            "speed": round(len(ok) / dt, 1), "status": "done" if not failed else ("partial" if ok else "failed"),
        })
        await self.store.log("INFO" if not failed else "WARN", f"tg:{tg.id} renamed {len(ok)}/{len(items)} items in {dt:.2f}s")
        head = f"✅ Renamed {len(ok)} items" + (f" · ❗{failed} failed" if failed else "")
        await status.edit_text(f"{head}\n\n{summary(u)}\n⏱️ {dt:.2f}s", parse_mode=ParseMode.HTML)

    def walk(self, tree, h, folders):
        for n in tree.kids(h):
            if not n.is_file:
                yield from self.walk(tree, n.h, folders)
                if folders:
                    yield n
            else:
                yield n

    async def on_error(self, update, ctx: ContextTypes.DEFAULT_TYPE):
        log.exception("bot error", exc_info=ctx.error)
        await self.store.log("ERROR", f"{type(ctx.error).__name__}: {str(ctx.error)[:300]}")


COMMANDS = [
    ("prefix", "Set your prefix"), ("rename", "email password — rename all"),
    ("folder", "Toggle folder rename"), ("swap", "Toggle swap mode"), ("settings", "Show settings"), ("start", "Help"),
]


def build_application(token, store):
    bot = MegaRenamerBot(store)
    app = Application.builder().token(token).concurrent_updates(True).build()
    handlers = {
        "start": bot.start, "help": bot.start, "prefix": bot.prefix, "rename": bot.rename, "settings": bot.settings,
        "folder": bot.toggle("folders", "📂 Folder Rename"), "swap": bot.toggle("swap", "🔁 Swap Mode"),
    }
    for name, fn in handlers.items():
        app.add_handler(CommandHandler(name, fn))
    app.add_error_handler(bot.on_error)

    async def post_init(application):
        await application.bot.set_my_commands([BotCommand(c, d) for c, d in COMMANDS])
    app.post_init = post_init
    return app
