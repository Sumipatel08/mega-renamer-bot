import asyncio
import html
import logging
import os
import re
import time

import httpx
from telegram import BotCommand, BotCommandScopeChat, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

from .client import MegaClient, MegaError

log = logging.getLogger("megabot")
ON, OFF = "✅ Enabled", "🚫 Disabled"
EXT = re.compile(r"\.[A-Za-z0-9]{1,5}$")
LINE = "━━━━━━━━━━━━━━━━━━"

HELP = f"""⚡ <b>MEGA RENAMER</b> ⚡
<i>Fast bulk renamer for your MEGA cloud</i>
{LINE}
<b>1.</b> /prefix <code>@YourChannel [TG]</code>
<b>2.</b> /rename <code>email password</code>
{LINE}
⚙️ /settings — settings panel
📂 /folder — rename folders on/off
🔁 /swap — keep old name after the prefix on/off
🆔 /id — show your Telegram ID

<code>Movie.Hindi.720p.mkv</code> ➜ <code>@YourChannel [TG].mkv</code>
🔒 Your email and password are used once and never stored."""

OWNER_HELP = f"""
{LINE}
👑 <b>Owner panel</b>
/auth <code>user_id</code> — allow a user
/unauth <code>user_id</code> — remove a user
/users — list allowed users
/stats — bot statistics"""


def new_name(name, prefix, keep_old, is_file=True):
    """Default: replace the whole name with the prefix (keeping the extension). Swap mode keeps the old name after the prefix."""
    m = EXT.search(name) if is_file else None
    ext = m.group(0) if m and m.start() > 0 else ""
    if keep_old:
        if name.startswith(prefix):
            return None
        sep = "" if prefix[-1] in " ._-" else " "
        return f"{prefix}{sep}{name}"
    result = f"{prefix}{ext}"
    return None if result == name else result


def bar(done, total, width=12):
    filled = round(width * done / total) if total else width
    return "▰" * filled + "▱" * (width - filled)


def summary(user):
    return (
        f"🔤 Prefix: {html.escape(user.get('prefix') or 'Not set')}\n"
        f"📂 Folder Rename: {ON if user.get('folders') else OFF}\n"
        f"🔁 Swap Mode: {ON if user.get('swap') else OFF}"
    )


def settings_keyboard(user):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(f"📂 Folders: {'ON' if user.get('folders') else 'OFF'}", callback_data="toggle:folders"),
        InlineKeyboardButton(f"🔁 Swap: {'ON' if user.get('swap') else 'OFF'}", callback_data="toggle:swap"),
    ]])


class MegaRenamerBot:
    def __init__(self, store, owner_id):
        self.store = store
        self.owner_id = owner_id
        self.http = httpx.AsyncClient(limits=httpx.Limits(max_connections=20), timeout=90)
        self.locks = {}

    async def send(self, update, text, **kw):
        return await update.effective_chat.send_message(text, parse_mode=ParseMode.HTML, disable_web_page_preview=True, **kw)

    async def user(self, update):
        return await self.store.get_user(update.effective_user.id) or {}

    def is_owner(self, update):
        return update.effective_user.id == self.owner_id

    async def allowed(self, update):
        tg = update.effective_user
        if tg.id == self.owner_id or (await self.user(update)).get("authorized"):
            return True
        await self.send(update, f"⛔ <b>Access denied</b>\nYou are not authorized to use this bot.\n\n🆔 Your ID: <code>{tg.id}</code>\nThe owner has been notified.")
        await self.store.update_user(tg.id, username=tg.username or tg.first_name)
        try:
            await update.get_bot().send_message(
                self.owner_id,
                f"🔔 <b>Access request</b>\n👤 {html.escape(tg.full_name)} (@{html.escape(tg.username or '-')})\n🆔 <code>{tg.id}</code>",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✅ Authorize", callback_data=f"auth:{tg.id}")]]),
            )
        except Exception as e:
            log.warning("owner notify failed: %s", e)
        return False

    def guard(self, fn, owner_only=False):
        async def wrapped(update: Update, ctx):
            if owner_only and not self.is_owner(update):
                await self.send(update, "👑 Only the owner can use this command.")
                return
            if not owner_only and not await self.allowed(update):
                return
            await fn(update, ctx)
        return wrapped

    async def start(self, update: Update, ctx):
        await self.send(update, HELP + (OWNER_HELP if self.is_owner(update) else ""))

    async def my_id(self, update: Update, ctx):
        await self.send(update, f"🆔 Your ID: <code>{update.effective_user.id}</code>")

    async def prefix(self, update: Update, ctx):
        parts = update.effective_message.text.split(None, 1)
        value = parts[1].strip() if len(parts) > 1 else ""
        if not value:
            await self.send(update, "Usage: /prefix <code>@YourChannel [TG]</code>")
            return
        if "/" in value or len(value) > 200:
            await self.send(update, "❌ The prefix can't contain <code>/</code> or be longer than 200 characters.")
            return
        await self.store.update_user(update.effective_user.id, prefix=value)
        await self.send(update, f"✅ Prefix updated to: {html.escape(value)}")

    def toggle(self, field, label):
        async def handler(update: Update, ctx):
            val = not (await self.user(update)).get(field)
            await self.store.update_user(update.effective_user.id, **{field: val})
            await self.send(update, f"{label}: {ON if val else OFF}")
        return handler

    async def settings(self, update: Update, ctx):
        u = await self.user(update)
        await self.send(update, f"⚙️ <b>Settings</b>\n{LINE}\n{summary(u)}", reply_markup=settings_keyboard(u))

    async def on_toggle(self, update: Update, ctx):
        q = update.callback_query
        if not (self.is_owner(update) or (await self.user(update)).get("authorized")):
            await q.answer("⛔ Not authorized", show_alert=True)
            return
        field = q.data.split(":", 1)[1]
        u = await self.user(update)
        await self.store.update_user(update.effective_user.id, **{field: not u.get(field)})
        u = await self.user(update)
        await q.answer("Updated")
        await q.edit_message_text(f"⚙️ <b>Settings</b>\n{LINE}\n{summary(u)}", parse_mode=ParseMode.HTML, reply_markup=settings_keyboard(u))

    async def rename(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        try:
            await update.effective_message.delete()
        except Exception:
            pass
        if len(ctx.args) < 2:
            await self.send(update, "Usage: /rename <code>email password [2fa]</code>")
            return
        u = await self.user(update)
        if not u.get("prefix"):
            await self.send(update, "❌ Set a prefix first: /prefix <code>@YourChannel [TG]</code>")
            return
        tg = update.effective_user
        lock = self.locks.setdefault(tg.id, asyncio.Lock())
        if lock.locked():
            await self.send(update, "⏳ A rename is already running. Please wait for it to finish.")
            return
        async with lock:
            await self.run_rename(update, ctx, u, tg)

    async def run_rename(self, update, ctx, u, tg):
        prefix, folders, swap = u["prefix"], bool(u.get("folders")), bool(u.get("swap"))
        status = await self.send(update, "🔐 Logging in to MEGA…")
        t0 = time.perf_counter()
        last = [0.0]

        async def progress(done, total):
            if time.perf_counter() - last[0] < 1.2 or done >= total:
                return
            last[0] = time.perf_counter()
            await self.safe_edit(status, f"⚡ <b>Renaming…</b>\n<code>{bar(done, total)}</code> {done * 100 // total}%\n{done}/{total} items")

        client = MegaClient(self.http)
        try:
            await client.login(ctx.args[0], ctx.args[1], ctx.args[2] if len(ctx.args) > 2 else None)
            await self.safe_edit(status, "📂 Reading your cloud drive…")
            tree = await client.fetch_tree()
            items = [(n, nn) for n in self.walk(tree, tree.root, folders) if (nn := new_name(n.name, prefix, swap, n.is_file))]
            if items:
                await self.safe_edit(status, f"⚡ <b>Renaming…</b>\n<code>{bar(0, len(items))}</code> 0%\n0/{len(items)} items")
            ok, failed = await client.rename_many(items, on_progress=progress) if items else ([], 0)
        except MegaError as e:
            await self.safe_edit(status, f"❌ {html.escape(str(e))}")
            await self.store.log("WARN", f"tg:{tg.id} rename failed ({e})")
            return
        dt = time.perf_counter() - t0
        await self.store.add_job({
            "tg_id": tg.id, "username": tg.username or tg.first_name, "mode": "swap" if swap else "replace", "args": prefix,
            "folder": "/", "total": len(items), "ok": len(ok), "failed": failed, "duration": round(dt, 2),
            "speed": round(len(ok) / dt, 1), "status": "done" if not failed else ("partial" if ok else "failed"),
        })
        await self.store.log("INFO" if not failed else "WARN", f"tg:{tg.id} renamed {len(ok)}/{len(items)} items in {dt:.2f}s")
        head = f"✅ Renamed {len(ok)} items" + (f" · ❗{failed} failed" if failed else "") if items else "✅ Nothing to rename — everything already matches."
        await self.safe_edit(status, f"{head}\n\n{summary(u)}\n⏱️ {dt:.2f}s")

    async def safe_edit(self, msg, text):
        try:
            await msg.edit_text(text, parse_mode=ParseMode.HTML)
        except BadRequest as e:
            if "not modified" not in str(e).lower():
                log.warning("edit failed: %s", e)

    def walk(self, tree, h, folders):
        for n in tree.kids(h):
            if not n.is_file:
                yield from self.walk(tree, n.h, folders)
                if folders:
                    yield n
            else:
                yield n

    def target_id(self, update, ctx):
        reply = update.effective_message.reply_to_message
        if reply and reply.from_user:
            return reply.from_user.id
        if ctx.args and ctx.args[0].lstrip("-").isdigit():
            return int(ctx.args[0])
        return None

    async def auth(self, update: Update, ctx):
        uid = self.target_id(update, ctx)
        if not uid:
            await self.send(update, "Usage: /auth <code>user_id</code> (or reply to their message)")
            return
        await self.set_auth(update.get_bot(), uid, True)
        await self.send(update, f"✅ User <code>{uid}</code> authorized.")

    async def unauth(self, update: Update, ctx):
        uid = self.target_id(update, ctx)
        if not uid:
            await self.send(update, "Usage: /unauth <code>user_id</code>")
            return
        await self.store.update_user(uid, authorized=False)
        await self.store.log("INFO", f"owner removed access for tg:{uid}")
        await self.send(update, f"🚫 User <code>{uid}</code> unauthorized.")

    async def set_auth(self, bot, uid, value):
        await self.store.update_user(uid, authorized=value)
        await self.store.log("INFO", f"owner authorized tg:{uid}")
        try:
            await bot.send_message(uid, "🎉 You're authorized! Send /start to begin.")
        except Exception:
            pass

    async def on_auth_button(self, update: Update, ctx):
        q = update.callback_query
        if not self.is_owner(update):
            await q.answer("👑 Owner only", show_alert=True)
            return
        uid = int(q.data.split(":", 1)[1])
        await self.set_auth(ctx.bot, uid, True)
        await q.answer("Authorized")
        await q.edit_message_text(f"✅ User <code>{uid}</code> authorized.", parse_mode=ParseMode.HTML)

    async def users(self, update: Update, ctx):
        rows = await self.store.authorized_users()
        if not rows:
            await self.send(update, "No authorized users yet. Use /auth <code>user_id</code>")
            return
        lines = [f"• <code>{r['tg_id']}</code> @{html.escape(str(r.get('username') or '-'))}" for r in rows[:100]]
        await self.send(update, f"👥 <b>Authorized users ({len(rows)})</b>\n{LINE}\n" + "\n".join(lines))

    async def stats(self, update: Update, ctx):
        s = await self.store.stats()
        await self.send(update, (
            f"📊 <b>Bot stats</b>\n{LINE}\n👥 Authorized users: {s['authorized']}\n🧾 Jobs: {s['jobs']}\n"
            f"✅ Items renamed: {s['renamed']}\n❗ Failed: {s['failed']}\n⚡ Avg speed: {s['avg_speed']} items/s"
        ))

    async def on_error(self, update, ctx: ContextTypes.DEFAULT_TYPE):
        log.error("bot error", exc_info=ctx.error)
        await self.store.log("ERROR", f"{type(ctx.error).__name__}: {str(ctx.error)[:300]}")


COMMANDS = [
    ("prefix", "Set your prefix"), ("rename", "email password — rename all"), ("settings", "Settings panel"),
    ("folder", "Toggle folder rename"), ("swap", "Toggle keep-old-name mode"), ("id", "Show your ID"), ("start", "Help"),
]
OWNER_COMMANDS = COMMANDS + [
    ("auth", "Authorize a user"), ("unauth", "Remove a user"), ("users", "List users"), ("stats", "Bot stats"),
]


def build_application(token, store, owner_id):
    bot = MegaRenamerBot(store, owner_id)
    app = Application.builder().token(token).concurrent_updates(True).build()
    open_cmds = {"start": bot.start, "help": bot.start, "id": bot.my_id}
    user_cmds = {
        "prefix": bot.prefix, "rename": bot.rename, "settings": bot.settings,
        "folder": bot.toggle("folders", "📂 Folder Rename"), "swap": bot.toggle("swap", "🔁 Swap Mode"),
    }
    owner_cmds = {"auth": bot.auth, "unauth": bot.unauth, "users": bot.users, "stats": bot.stats}
    for name, fn in open_cmds.items():
        app.add_handler(CommandHandler(name, fn))
    for name, fn in user_cmds.items():
        app.add_handler(CommandHandler(name, bot.guard(fn)))
    for name, fn in owner_cmds.items():
        app.add_handler(CommandHandler(name, bot.guard(fn, owner_only=True)))
    app.add_handler(CallbackQueryHandler(bot.on_toggle, pattern=r"^toggle:(folders|swap)$"))
    app.add_handler(CallbackQueryHandler(bot.on_auth_button, pattern=r"^auth:\d+$"))
    app.add_error_handler(bot.on_error)

    async def post_init(application):
        await application.bot.set_my_commands([BotCommand(c, d) for c, d in COMMANDS])
        try:
            await application.bot.set_my_commands([BotCommand(c, d) for c, d in OWNER_COMMANDS], scope=BotCommandScopeChat(owner_id))
        except Exception as e:
            log.warning("owner command menu not set (owner must /start the bot first): %s", e)
    app.post_init = post_init
    return app


def owner_from_env():
    return int(os.environ["OWNER_ID"])
