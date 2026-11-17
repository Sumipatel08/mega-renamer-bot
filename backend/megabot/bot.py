import fnmatch
import html
import logging
import time

import httpx
from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

from .client import MegaClient, MegaError
from .renamer import plan

log = logging.getLogger("megabot")
PAGE = 40
TREE_TTL = 300

HELP = """<b>MEGA Bulk Renamer</b> — renames instantly, no preview.

<b>Account</b>
/login <code>email password [2fa]</code> — use your existing MEGA account (message is auto-deleted, password never stored)
/logout · /me

<b>Navigate</b>
/ls — list current folder · /folders — tap to open
/cd <code>/Movies/Show</code> · /cd <code>..</code> · /refresh

<b>Scope</b>
/filter <code>*.mkv</code> (or <code>off</code>) · /recursive <code>on|off</code>

<b>Rename (applies to files in current folder)</b>
/prefix <code>[HD] </code>
/suffix <code>_final</code> (before extension)
/replace <code>old | new</code>
/remove <code>text</code>
/regex <code>^(\\d+)\\. | Ep \\1 - </code>
/number <code>Episode {n} [start] [pad]</code> ({name} = old name)
/case <code>upper|lower|title|sentence</code>
/undo — revert the last rename job"""


class MegaRenamerBot:
    def __init__(self, store):
        self.store = store
        self.http = httpx.AsyncClient(limits=httpx.Limits(max_connections=20), timeout=90)
        self.cache = {}

    async def send(self, update, text, **kw):
        return await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML, disable_web_page_preview=True, **kw)

    async def session(self, update):
        """Return (client, tree, user) for the caller, or None after replying with an error."""
        tg_id = update.effective_user.id
        user = await self.store.get_user(tg_id)
        sess = self.store.decode_session(user) if user and user.get("logged_in") else None
        if not sess:
            await self.send(update, "You're not logged in. Use /login <code>email password</code>")
            return None
        cached = self.cache.get(tg_id)
        if cached and cached[0].sid == sess["sid"] and time.time() - cached[2] < TREE_TTL:
            return cached[0], cached[1], user
        client = MegaClient(self.http, sess["sid"], sess["mk"], sess["uh"])
        try:
            tree = await client.fetch_tree()
        except MegaError as e:
            await self.send(update, f"❌ {html.escape(str(e))}")
            return None
        self.cache[tg_id] = (client, tree, time.time())
        return client, tree, user

    def cwd(self, tree, user):
        c = user.get("cwd")
        return c if c in tree.nodes and not tree.nodes[c].is_file else tree.root

    async def start(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        await self.send(update, HELP)

    async def login(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        msg = update.effective_message
        try:
            await msg.delete()
        except Exception:
            pass
        if len(ctx.args) < 2:
            await self.send(update, "Usage: /login <code>email password [2fa_code]</code>")
            return
        email, password = ctx.args[0], ctx.args[1]
        mfa = ctx.args[2] if len(ctx.args) > 2 else None
        status = await update.effective_chat.send_message("🔐 Logging in to MEGA…")
        client = MegaClient(self.http)
        try:
            await client.login(email, password, mfa)
        except MegaError as e:
            await status.edit_text(f"❌ Login failed: {e}")
            await self.store.log("WARN", f"login failed for tg:{update.effective_user.id} ({e})")
            return
        user = update.effective_user
        await self.store.save_session(user.id, user.username or user.first_name, email.lower(), client)
        self.cache.pop(user.id, None)
        await self.store.log("INFO", f"tg:{user.id} logged in to MEGA")
        await status.edit_text("✅ Logged in. Your message with the password was deleted.\nUse /ls or /folders to start.")

    async def logout(self, update: Update, ctx):
        await self.store.logout(update.effective_user.id)
        self.cache.pop(update.effective_user.id, None)
        await self.send(update, "👋 Logged out and session removed.")

    async def me(self, update: Update, ctx):
        s = await self.session(update)
        if not s:
            return
        _, tree, user = s
        files = sum(1 for n in tree.nodes.values() if n.is_file)
        await self.send(update, (
            f"<b>Account:</b> {html.escape(user.get('email', ''))}\n<b>Folder:</b> <code>{html.escape(tree.path(self.cwd(tree, user)))}</code>\n"
            f"<b>Filter:</b> <code>{html.escape(user.get('filter') or '*')}</code> · <b>Recursive:</b> {'on' if user.get('recursive') else 'off'}\n"
            f"<b>Total files in cloud:</b> {files}"
        ))

    async def refresh(self, update: Update, ctx):
        self.cache.pop(update.effective_user.id, None)
        if await self.session(update):
            await self.send(update, "🔄 File list refreshed.")

    async def ls(self, update: Update, ctx):
        s = await self.session(update)
        if not s:
            return
        _, tree, user = s
        cwd = self.cwd(tree, user)
        kids = sorted(tree.kids(cwd), key=lambda n: (n.is_file, n.name.lower()))
        page = int(ctx.args[0]) if ctx.args and ctx.args[0].isdigit() else 1
        chunk = kids[(page - 1) * PAGE: page * PAGE]
        lines = [f"📂 <code>{html.escape(tree.path(cwd))}</code> — {len(kids)} items (page {page})"]
        lines += [("📄 " if n.is_file else "📁 ") + html.escape(n.name) for n in chunk]
        if len(kids) > page * PAGE:
            lines.append(f"\nMore: /ls {page + 1}")
        await self.send(update, "\n".join(lines) if kids else lines[0] + "\n(empty)")

    async def folders(self, update: Update, ctx):
        s = await self.session(update)
        if not s:
            return
        _, tree, user = s
        await self.show_folders(update, tree, self.cwd(tree, user))

    async def show_folders(self, update, tree, cwd, edit=False):
        subs = sorted((n for n in tree.kids(cwd) if not n.is_file), key=lambda n: n.name.lower())[:60]
        rows = [[InlineKeyboardButton("📁 " + n.name[:40], callback_data=f"cd:{n.h}")] for n in subs]
        nav = [InlineKeyboardButton("🏠 Root", callback_data="cd:root")]
        if cwd != tree.root:
            nav.insert(0, InlineKeyboardButton("⬆️ Up", callback_data=f"cd:{tree.nodes[cwd].p}"))
        rows.append(nav)
        files = sum(1 for n in tree.kids(cwd) if n.is_file)
        text = f"📂 <code>{html.escape(tree.path(cwd))}</code>\n{len(subs)} folders · {files} files"
        if edit:
            await update.callback_query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(rows))
        else:
            await self.send(update, text, reply_markup=InlineKeyboardMarkup(rows))

    async def on_cd_button(self, update: Update, ctx):
        q = update.callback_query
        await q.answer()
        s = await self.session(update)
        if not s:
            return
        _, tree, _ = s
        h = q.data.split(":", 1)[1]
        h = tree.root if h == "root" or h not in tree.nodes else h
        await self.store.update_user(update.effective_user.id, cwd=h)
        await self.show_folders(update, tree, h, edit=True)

    async def cd(self, update: Update, ctx):
        s = await self.session(update)
        if not s:
            return
        _, tree, user = s
        target = tree.resolve(self.cwd(tree, user), " ".join(ctx.args) or "/")
        if not target:
            await self.send(update, "❌ Folder not found. Try /folders")
            return
        await self.store.update_user(update.effective_user.id, cwd=target)
        await self.send(update, f"📂 Now in <code>{html.escape(tree.path(target))}</code>")

    async def set_filter(self, update: Update, ctx):
        pat = " ".join(ctx.args).strip()
        pat = None if pat.lower() in ("", "off", "*") else pat
        await self.store.update_user(update.effective_user.id, filter=pat)
        await self.send(update, f"🔎 Filter: <code>{html.escape(pat or '*')}</code>")

    async def set_recursive(self, update: Update, ctx):
        on = bool(ctx.args) and ctx.args[0].lower() in ("on", "yes", "true", "1")
        await self.store.update_user(update.effective_user.id, recursive=on)
        await self.send(update, f"🌲 Recursive: {'on (includes subfolders)' if on else 'off'}")

    def rename_handler(self, mode):
        async def handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
            text = update.effective_message.text or ""
            args = text.split(None, 1)[1] if len(text.split(None, 1)) > 1 else ""
            if mode == "case":
                args = args.strip().lower()
            if not args.strip():
                await self.send(update, f"Missing value. See /help for /{mode} usage.")
                return
            await self.run_rename(update, mode, args)
        return handler

    async def run_rename(self, update, mode, args):
        s = await self.session(update)
        if not s:
            return
        client, tree, user = s
        cwd = self.cwd(tree, user)
        flt = user.get("filter")
        targets = [n for n in tree.walk_files(cwd, bool(user.get("recursive"))) if not flt or fnmatch.fnmatch(n.name.lower(), flt.lower())]
        if not targets:
            await self.send(update, "No files match in this folder. Check /ls, /filter, /recursive.")
            return
        try:
            new_names = plan(mode, args, [n.name for n in targets])
        except ValueError as e:
            await self.send(update, f"❌ {e}")
            return
        items = [(n, new.strip()) for n, new in zip(targets, new_names) if new.strip() and new.strip() != n.name and "/" not in new]
        if not items:
            await self.send(update, "Nothing to change — all names already match.")
            return
        old_names = {n.h: n.name for n, _ in items}
        await self.execute(update, client, tree, mode, args, tree.path(cwd), items, old_names)

    async def execute(self, update, client, tree, mode, args, folder, items, old_names):
        status = await self.send(update, f"⚡ Renaming {len(items)} files…")
        t0 = time.perf_counter()
        try:
            ok, failed = await client.rename_many(items)
        except MegaError as e:
            await status.edit_text(f"❌ {e}")
            return
        dt = max(time.perf_counter() - t0, 0.001)
        speed = round(len(ok) / dt, 1)
        user = update.effective_user
        await self.store.add_job({
            "tg_id": user.id, "username": user.username or user.first_name, "mode": mode, "args": args[:200],
            "folder": folder, "total": len(items), "ok": len(ok), "failed": failed,
            "duration": round(dt, 2), "speed": speed, "status": "done" if not failed else ("partial" if ok else "failed"),
            "undo": [[n.h, old_names[n.h]] for n, _ in ok],
        })
        await self.store.log("INFO" if not failed else "WARN", f"tg:{user.id} {mode} → {len(ok)}/{len(items)} renamed in {dt:.2f}s ({speed} f/s)")
        sample = "\n".join(f"• {html.escape(old_names[n.h])} → {html.escape(new)}" for n, new in ok[:5])
        more = f"\n…and {len(ok) - 5} more" if len(ok) > 5 else ""
        await status.edit_text(
            f"✅ Renamed <b>{len(ok)}</b> files in {dt:.2f}s ({speed} files/s)" + (f" · ❗{failed} failed" if failed else "")
            + f"\n{sample}{more}\n\nMade a mistake? /undo", parse_mode=ParseMode.HTML,
        )

    async def undo(self, update: Update, ctx):
        s = await self.session(update)
        if not s:
            return
        client, tree, _ = s
        job = await self.store.last_undoable(update.effective_user.id)
        if not job:
            await self.send(update, "Nothing to undo.")
            return
        items = [(tree.nodes[h], old) for h, old in job.get("undo", []) if h in tree.nodes]
        await self.store.mark_undone(job["id"])
        if not items:
            await self.send(update, "Files from the last job no longer exist.")
            return
        old_names = {n.h: n.name for n, _ in items}
        await self.execute(update, client, tree, "undo", job["mode"], job["folder"], items, old_names)

    async def on_error(self, update, ctx: ContextTypes.DEFAULT_TYPE):
        log.exception("bot error", exc_info=ctx.error)
        await self.store.log("ERROR", f"{type(ctx.error).__name__}: {str(ctx.error)[:300]}")


COMMANDS = [
    ("start", "Show help"), ("help", "Show help"), ("login", "Login to MEGA"), ("logout", "Logout"),
    ("me", "Account & settings"), ("ls", "List current folder"), ("folders", "Browse folders"), ("cd", "Change folder"),
    ("refresh", "Reload file list"), ("filter", "Limit to pattern e.g. *.mkv"), ("recursive", "Include subfolders on/off"),
    ("prefix", "Add prefix"), ("suffix", "Add suffix"), ("replace", "Find | replace"), ("remove", "Remove text"),
    ("regex", "Regex | replacement"), ("number", "Sequential numbering"), ("case", "Change case"), ("undo", "Undo last job"),
]


def build_application(token, store):
    bot = MegaRenamerBot(store)
    app = Application.builder().token(token).concurrent_updates(True).build()
    simple = {
        "start": bot.start, "help": bot.start, "login": bot.login, "logout": bot.logout, "me": bot.me,
        "ls": bot.ls, "folders": bot.folders, "cd": bot.cd, "refresh": bot.refresh, "filter": bot.set_filter,
        "recursive": bot.set_recursive, "undo": bot.undo,
    }
    for name, fn in simple.items():
        app.add_handler(CommandHandler(name, fn))
    for mode in ("prefix", "suffix", "replace", "remove", "regex", "number", "case"):
        app.add_handler(CommandHandler(mode, bot.rename_handler(mode)))
    app.add_handler(CallbackQueryHandler(bot.on_cd_button, pattern=r"^cd:"))
    app.add_error_handler(bot.on_error)

    async def post_init(application):
        await application.bot.set_my_commands([BotCommand(c, d) for c, d in COMMANDS])
    app.post_init = post_init
    return app
