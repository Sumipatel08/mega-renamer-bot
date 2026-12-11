import asyncio
from functools import wraps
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
from .manager import MANAGER_COMMANDS, attach_manager
from .names import EXT, new_name  # noqa: F401
from .updater import UpdateCoordinator

log = logging.getLogger("megabot")
ON, OFF = "✅ Enabled", "🚫 Disabled"
NOTIFY_EVERY = 600
LOGIN_COOLDOWN = 120
LINE = "━━━━━━━━━━━━━━━━━━"

HELP = f"""☁️ <b>MEGA RENAMER</b>
<blockquote>❝ <b>Aapka cloud control center, aapka style.</b> ❞</blockquote>
{LINE}
🚀 <b>Shuru kaise karein</b>
<b>1.</b> /login <code>email password [2fa]</code> (private chat)
<b>2.</b> /prefix <code>@YourChannel [TG]</code>
<b>3.</b> /rename

⚙️ /settings  ·  📂 /folder  ·  🔁 /swap
🆔 /id  ·  🚪 /logout
🤖 /manager  ·  /autocreate on
📥 /inbox — text, images aur files save karein

🔒 /login ka password save nahi hota. Manager credentials encrypted save hote hain.
👇 Neeche buttons se guide ya settings kholein."""

OWNER_HELP = f"""
{LINE}
👑 <b>Owner controls</b>
/auth <code>user_id</code> · /unauth <code>user_id</code>
/users · /stats · /credentials
/update · /updatestatus — host updater setup required"""

GUIDE = f"""📘 <b>Quick guide</b>
{LINE}
🔐 <b>Login:</b> /login <code>email password [2fa]</code>
🏷 <b>Prefix:</b> /prefix <code>@YourChannel [TG]</code>
⚡ <b>Rename:</b> /rename

Default mode mein purana filename replace hota hai aur extension rehta hai:
<code>Movie.mkv</code> → <code>@YourChannel [TG].mkv</code>

🔁 /swap se purana naam prefix ke baad rakhein.
📂 /folder se folder rename ON/OFF karein.
⚙️ /settings mein dono options dekhein.
🚪 /logout saved session hata deta hai."""


def home_keyboard(owner_private):
    rows = [[InlineKeyboardButton("📘 Quick guide", callback_data="home:guide"),
             InlineKeyboardButton("⚙️ Settings", callback_data="home:settings")]]
    if owner_private:
        rows.extend([
            [InlineKeyboardButton("👥 Accounts", callback_data="accs"),
             InlineKeyboardButton("📂 Folders", callback_data="fo")],
            [InlineKeyboardButton("🗂 Folder job settings", callback_data="jobsettings")],
        ])
    return InlineKeyboardMarkup(rows)



def bar(done, total, width=12):
    filled = round(width * done / total) if total else width
    return "▰" * filled + "▱" * (width - filled)


def keep_old_names(user):
    # Old installations may have swap enabled from a previous default/choice.
    # The new default applies until a user explicitly chooses a mode again.
    return user.get("name_mode_version") == 1 and bool(user.get("swap"))


def summary(user):
    return (
        f"🔤 <b>Prefix:</b> <code>{html.escape(user.get('prefix') or 'Not set')}</code>\n"
        f"📂 <b>Folder Rename: {ON if user.get('folders') else OFF}</b>\n"
        f"🔁 <b>Swap Mode: {ON if keep_old_names(user) else OFF}</b>\n"
        f"📝 <b>Naam:</b> {'Prefix + purana naam' if keep_old_names(user) else 'Sirf prefix'}"
    )


def settings_keyboard(user):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"📂 Folders: {'ON' if user.get('folders') else 'OFF'}", callback_data="toggle:folders"),
         InlineKeyboardButton(f"📝 Naam: {'Prefix + purana' if keep_old_names(user) else 'Sirf prefix'}", callback_data="toggle:swap")],
        [InlineKeyboardButton("🏠 Main menu", callback_data="home:overview")],
    ])


def account_operation(fn):
    @wraps(fn)
    async def guarded(self, update, ctx):
        if fn.__name__ in ("login", "rename"):
            try:
                await update.effective_message.delete()
            except Exception:
                pass
        uid = update.effective_user.id
        lock = self.locks.setdefault(uid, asyncio.Lock())
        busy = "⏳ A MEGA operation is already running. Please wait for it to finish."
        if lock.locked():
            return await self.send(update, busy)
        async with lock:
            if self.updater.maintenance:
                return await self.send(update, "⏳ Update chal raha hai. Thodi der baad try karein.")
            u = await self.user(update)
            emails = {u.get("email", "").strip().lower()}
            if fn.__name__ != "logout" and len(ctx.args) >= 2:
                emails.add(ctx.args[0].strip().lower())
            emails.discard("")
            if emails & self.busy_accounts:
                return await self.send(update, busy)
            self.busy_accounts.update(emails)
            try:
                return await fn(self, update, ctx, u)
            finally:
                self.busy_accounts.difference_update(emails)
    return guarded


class MegaRenamerBot:
    def __init__(self, store, owner_id):
        self.store = store
        self.owner_id = owner_id
        self.http = httpx.AsyncClient(limits=httpx.Limits(max_connections=20), timeout=90)
        self.locks = {}
        self.busy_accounts = set()
        self.notified = {}
        self.fail_until = {}
        self.signup_after = 0
        self.signup_lock = asyncio.Lock()
        self.manager = None
        self.updater = UpdateCoordinator(self)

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
        if time.time() - self.notified.get(tg.id, 0) < NOTIFY_EVERY:
            return False
        self.notified[tg.id] = time.time()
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

    def home_text(self, update):
        return HELP + (OWNER_HELP if self.is_owner(update) else "")

    async def home_buttons(self, update):
        chat = update.effective_chat
        user = await self.user(update) if update.effective_user else {}
        return home_keyboard(bool(chat and chat.type == "private" and (self.is_owner(update) or user.get("authorized"))))

    async def start(self, update: Update, ctx):
        await self.send(update, self.home_text(update), reply_markup=await self.home_buttons(update))

    async def on_home(self, update: Update, ctx):
        query = update.callback_query
        action = query.data.split(":", 1)[1]
        if action == "settings":
            chat = update.effective_chat
            if not chat or chat.type != "private":
                await query.answer("Settings private chat mein kholein.", show_alert=True)
                return
            user = await self.user(update)
            if not (self.is_owner(update) or user.get("authorized")):
                await query.answer("⛔ Not authorized", show_alert=True)
                return
            await query.answer()
            await query.edit_message_text(f"⚙️ <b>Rename settings</b>\n{LINE}\n{summary(user)}\n\n<blockquote>❝ /rename ka naam mode button se badlein. ❞</blockquote>\nImported folders ke liye /jobsettings.",
                                          parse_mode=ParseMode.HTML, reply_markup=settings_keyboard(user))
            return
        await query.answer()
        if action == "guide":
            keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("🏠 Main menu", callback_data="home:overview")]])
            await query.edit_message_text(GUIDE, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        elif action == "overview":
            await query.edit_message_text(self.home_text(update), parse_mode=ParseMode.HTML,
                                          reply_markup=await self.home_buttons(update))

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
        await self.send(update, f"✅ <b>Prefix updated to: {html.escape(value)}</b>\n"
                                "<blockquote>❝ Aapka naam, aapki pehchaan. ❞</blockquote>")

    def toggle(self, field, label):
        async def handler(update: Update, ctx):
            user = await self.user(update)
            val = not (keep_old_names(user) if field == "swap" else user.get(field))
            fields = {field: val}
            if field == "swap":
                fields["name_mode_version"] = 1
            await self.store.update_user(update.effective_user.id, **fields)
            await self.send(update, f"{label}: {ON if val else OFF}")
        return handler

    async def settings(self, update: Update, ctx):
        u = await self.user(update)
        await self.send(update, f"⚙️ <b>Settings</b>\n{LINE}\n{summary(u)}\n\n<blockquote>❝ /rename ka naam mode button se badlein. ❞</blockquote>\nImported folders ke liye /jobsettings.", reply_markup=settings_keyboard(u))

    async def on_toggle(self, update: Update, ctx):
        q = update.callback_query
        if not (self.is_owner(update) or (await self.user(update)).get("authorized")):
            await q.answer("⛔ Not authorized", show_alert=True)
            return
        field = q.data.split(":", 1)[1]
        u = await self.user(update)
        value = not (keep_old_names(u) if field == "swap" else u.get(field))
        fields = {field: value}
        if field == "swap":
            fields["name_mode_version"] = 1
        await self.store.update_user(update.effective_user.id, **fields)
        u = await self.user(update)
        await q.answer("Updated")
        await q.edit_message_text(f"⚙️ <b>Settings</b>\n{LINE}\n{summary(u)}\n\n<blockquote>❝ /rename ka naam mode button se badlein. ❞</blockquote>\nImported folders ke liye /jobsettings.", parse_mode=ParseMode.HTML, reply_markup=settings_keyboard(u))

    @account_operation
    async def rename(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE, u):
        if len(ctx.args) < 2 and not u.get("session"):
            await self.send(update, "🔐 Log in once first: /login <code>email password [2fa]</code>\nAfter that, just send /rename.")
            return
        if not u.get("prefix"):
            await self.send(update, "❌ Set a prefix first: /prefix <code>@YourChannel [TG]</code>")
            return
        tg = update.effective_user
        await self.run_rename(update, ctx, u, tg)

    async def run_rename(self, update, ctx, u, tg, *, get_client=None, expire_session=None):
        prefix, folders, swap = u["prefix"], bool(u.get("folders")), keep_old_names(u)
        status = await self.send(update, "🔐 Connecting to MEGA…")
        t0 = time.perf_counter()
        last = [0.0]

        async def progress(done, total):
            if time.perf_counter() - last[0] < 1.2 or done >= total:
                return
            last[0] = time.perf_counter()
            await self.safe_edit(status, f"⚡ <b>Renaming…</b>\n<code>{bar(done, total)}</code> {done * 100 // total}%\n{done}/{total} items")

        client = None
        try:
            client = await get_client() if get_client else await self.get_client(update, ctx, u)
            if not client:
                await self.safe_edit(status, "⏳ Too many failed logins. Wait a couple of minutes before trying again (this protects your MEGA account).")
                return
            await self.safe_edit(status, "📂 Reading your cloud drive…")
            tree = await client.fetch_tree()
            items = [(n, nn) for n in self.walk(tree, tree.root, folders) if (nn := new_name(n.name, prefix, swap, n.is_file))]
            if items:
                await self.safe_edit(status, f"⚡ <b>Renaming…</b>\n<code>{bar(0, len(items))}</code> 0%\n0/{len(items)} items")
            ok, failed = await client.rename_many(items, on_progress=progress) if items else ([], 0)
        except MegaError as e:
            if e.code == -15 and (client or len(ctx.args) < 2):
                if expire_session:
                    await expire_session()
                else:
                    await self.store.logout(tg.id)
                command = "/addaccount" if expire_session else "/login"
                await self.safe_edit(status, f"❌ Your MEGA session expired. Log in again with {command} <code>email password [2fa]</code>")
            else:
                await self.safe_edit(status, f"❌ {html.escape(str(e))}. Stopped. Check your drive; some changes may already have been applied.")
            await self.store.log("WARN", f"tg:{tg.id} rename failed ({e})")
            return
        except Exception as e:
            log.exception("rename crashed")
            await self.safe_edit(status, "❌ Unexpected error. Please try again.")
            await self.store.log("ERROR", f"tg:{tg.id} rename crashed: {type(e).__name__}: {str(e)[:200]}")
            return
        dt = time.perf_counter() - t0
        await self.store.add_job({
            "tg_id": tg.id, "username": tg.username or tg.first_name, "mode": "swap" if swap else "replace", "args": prefix,
            "folder": "/", "total": len(items), "ok": len(ok), "failed": failed, "duration": round(dt, 2),
            "speed": round(len(ok) / dt, 1), "status": "done" if not failed else ("partial" if ok else "failed"),
        })
        await self.store.log("INFO" if not failed else "WARN", f"tg:{tg.id} renamed {len(ok)}/{len(items)} items in {dt:.2f}s")
        head = f"✅ <b>Renamed {len(ok)} items</b>" + (f" · ❗{failed} failed" if failed else "") if items else "✅ <b>Nothing to rename — everything already matches.</b>"
        await self.safe_edit(status, f"{head}\n\n{summary(u)}\n⏱️ {dt:.2f}s")

    async def mega_login(self, tg_id, args):
        """Full login (rate-limited). Saves the session so MEGA sees a single login, not one per rename."""
        return await self.authenticate(tg_id, args, save=lambda email, client: self.store.save_session(tg_id, email, client))

    async def authenticate(self, tg_id, args, *, save):
        email = args[0].strip().lower()
        if time.time() < max(self.fail_until.get(tg_id, 0), self.fail_until.get(email, 0)):
            return None
        client = MegaClient(self.http)
        try:
            await client.login(args[0], args[1], args[2] if len(args) > 2 else None)
        except MegaError as e:
            self.fail_until[email] = self.fail_until[tg_id] = time.time() + LOGIN_COOLDOWN
            await self.store.log("WARN", f"tg:{tg_id} MEGA login failed (code {e.code})")
            raise
        await save(email, client)
        await self.store.log("INFO", f"tg:{tg_id} logged in to MEGA (session saved)")
        return client

    async def get_client(self, update, ctx, u):
        tg_id = update.effective_user.id
        sess = self.store.decode_session(u)
        if sess and (len(ctx.args) < 2 or ctx.args[0].strip().lower() == u.get("email")):
            return MegaClient(self.http, sess["sid"], sess["mk"], sess["uh"])
        if len(ctx.args) < 2:
            raise MegaError(-15)
        client = await self.mega_login(tg_id, ctx.args)
        if client and sess:
            try:
                await MegaClient(self.http, sess["sid"], sess["mk"], sess["uh"]).request([{"a": "sml"}])
            except MegaError:
                await self.store.log("WARN", f"tg:{tg_id} previous session closure unconfirmed")
        return client

    @account_operation
    async def login(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE, u):
        if len(ctx.args) < 2:
            await self.send(update, "Usage: /login <code>email password [2fa]</code>")
            return
        if ctx.args[0].strip().lower() == u.get("email") and self.store.decode_session(u):
            await self.send(update, "✅ Already have a saved session for this account. Send /rename.")
            return
        status = await self.send(update, "🔐 Logging in to MEGA…")
        try:
            client = await self.get_client(update, ctx, u)
        except MegaError as e:
            await self.safe_edit(status, f"❌ Login failed: {html.escape(str(e))}\nWait 2 minutes before trying again.")
            return
        if not client:
            await self.safe_edit(status, "⏳ Too many failed logins. Wait a couple of minutes before trying again.")
            return
        await self.safe_edit(status, "✅ <b>Logged in.</b> Your message was deleted and the session was saved securely.\nNow just send /rename. No more logins needed.")

    @account_operation
    async def logout(self, update: Update, ctx, u):
        closed = True
        sess = self.store.decode_session(u)
        if sess:
            try:
                await MegaClient(self.http, sess["sid"], sess["mk"], sess["uh"]).request([{"a": "sml"}])
            except MegaError as e:
                closed = e.code == -15
        await self.store.logout(update.effective_user.id)
        await self.send(update, "👋 Logged out. Your saved session was removed." + ("" if closed else " MEGA did not confirm closure; check your active sessions."))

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
        if ctx.args and ctx.args[0].isdigit():
            return int(ctx.args[0])
        reply = update.effective_message.reply_to_message
        if not reply or not reply.from_user:
            return None
        if reply.from_user.is_bot:
            m = re.search(r"\b(\d{5,})\b", reply.text or "")
            return int(m.group(1)) if m else None
        return reply.from_user.id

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
        lines = [f"• <code>{r['tg_id']}</code> @{html.escape(str(r.get('username') or '-'))[:40]}" for r in rows]
        chunk = f"👥 <b>Authorized users ({len(rows)})</b>\n{LINE}"
        for line in lines:
            if len(chunk) + len(line) > 3900:
                await self.send(update, chunk)
                chunk = ""
            chunk += "\n" + line
        await self.send(update, chunk)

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
    ("login", "Login to MEGA once"), ("prefix", "Set your prefix"), ("rename", "Rename everything"), ("logout", "Logout"), ("settings", "Settings panel"),
    ("folder", "Toggle folder rename"), ("swap", "Toggle keep-old-name mode"), ("id", "Show your ID"), ("start", "Help"),
] + list(MANAGER_COMMANDS.items())
OWNER_COMMANDS = COMMANDS + [
    ("auth", "Authorize a user"), ("unauth", "Remove a user"), ("users", "List users"), ("stats", "Bot stats"),
    ("update", "Update the deployment"), ("updatestatus", "Check the update"),
]


def build_application(token, store, owner_id):
    bot = MegaRenamerBot(store, owner_id)
    app = Application.builder().token(token).concurrent_updates(True).build()
    open_cmds = {"start": bot.start, "help": bot.start, "id": bot.my_id}
    user_cmds = {
        "login": bot.login, "logout": bot.logout, "prefix": bot.prefix, "rename": bot.rename, "settings": bot.settings,
        "folder": bot.toggle("folders", "📂 Folder Rename"), "swap": bot.toggle("swap", "🔁 Swap Mode"),
    }
    owner_cmds = {"auth": bot.auth, "unauth": bot.unauth, "users": bot.users, "stats": bot.stats,
                  "update": bot.updater.request, "updatestatus": bot.updater.status}
    for name, fn in open_cmds.items():
        app.add_handler(CommandHandler(name, fn))
    for name, fn in user_cmds.items():
        app.add_handler(CommandHandler(name, bot.guard(fn)))
    for name, fn in owner_cmds.items():
        app.add_handler(CommandHandler(name, bot.guard(fn, owner_only=True)))
    app.add_handler(CallbackQueryHandler(bot.on_home, pattern=r"^home:(overview|guide|settings)$"))
    app.add_handler(CallbackQueryHandler(bot.on_toggle, pattern=r"^toggle:(folders|swap)$"))
    app.add_handler(CallbackQueryHandler(bot.on_auth_button, pattern=r"^auth:\d+$"))
    attach_manager(app, bot)
    app.add_error_handler(bot.on_error)

    async def post_init(application):
        await bot.updater.resume(application)
        await application.bot.set_my_commands([BotCommand(c, d) for c, d in COMMANDS])
        try:
            await application.bot.set_my_commands([BotCommand(c, d) for c, d in OWNER_COMMANDS], scope=BotCommandScopeChat(owner_id))
        except Exception as e:
            log.warning("owner command menu not set (owner must /start the bot first): %s", e)
    app.post_init = post_init
    async def post_shutdown(application):
        await bot.updater.stop()
        await bot.http.aclose()

    app.post_shutdown = post_shutdown
    return app


def owner_from_env():
    return int(os.environ["OWNER_ID"])
