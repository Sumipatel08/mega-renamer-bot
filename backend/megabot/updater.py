"""Owner-requested updates coordinated with a separately running host worker."""
import asyncio
import logging
import os
import time
import uuid
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

log = logging.getLogger(__name__)
ID = "compose-updater"
ACTIVE = ("queued", "running")
RESULTS = {
    "updated": "✅ Update complete. Bot aur dashboard naye version par hain.",
    "unchanged": "✅ Bot pehle se latest version par hai.",
    "dirty": "❌ Update ruka: server checkout mein local changes hain. Unhe pehle handle karein.",
    "upstream": "❌ Update ruka: current branch ka origin upstream configure nahi hai.",
    "fetch": "❌ Update fetch nahi hua. Server par Git access aur network check karein.",
    "diverged": "❌ Update ruka: branch fast-forward nahi ho sakti. Server par Git status check karein.",
    "deploy": "❌ Update deploy nahi hua ya adhoora ho sakta hai. Server par docker compose ps aur logs check karein.",
    "unexpected": "❌ Update ka result uncertain hai. Server par deployment check karein aur updater ko reset karein.",
}


def enabled():
    return os.environ.get("MEGABOT_UPDATER_ENABLED", "false").lower() == "true"


def now_ms():
    return int(time.time() * 1000)


class UpdateCoordinator:
    def __init__(self, bot):
        self.bot = bot
        self.maintenance = False
        self.request_id = None
        self.task = None

    @property
    def collection(self):
        return self.bot.store.db.bot_updater

    def busy(self):
        manager = self.bot.manager
        managers = list(getattr(self.bot, "managers", {}).values())
        if manager and manager not in managers:
            managers.append(manager)
        return (any(lock.locked() for lock in self.bot.locks.values()) or bool(self.bot.busy_accounts)
                or any(m.lock.locked() or m.auto_waiting or getattr(m, "queue_saving", 0) or m.pending_signup or m.folder_job for m in managers))

    async def request(self, update, ctx):
        if not update.effective_chat or update.effective_chat.type != "private":
            await self.bot.send(update, "👑 /update sirf owner ki private chat mein use karein.")
            return
        if ctx.args:
            await self.bot.send(update, "Usage: /update (server ki current tracking branch update hogi).")
            return
        if not enabled():
            await self.bot.send(update, "Updater configured nahi hai. Owner ki private chat mein /updatesetup kholein.")
            return
        if self.maintenance or self.busy():
            await self.bot.send(update, "⏳ Update ya MEGA job chal raha hai, ya signup/folder job pending hai. Pehle use finish ya cancel karein.")
            return
        # This reservation happens before the first await, so new operations cannot race it.
        self.maintenance = True
        self.request_id = uuid.uuid4().hex
        try:
            result = await self.collection.update_one(
                {"_id": ID, "heartbeat_ms": {"$gte": now_ms() - 30000}, "state": {"$nin": list(ACTIVE)},
                 "requires_manual_repair": {"$ne": True},
                 "$or": [{"notified": {"$ne": False}}, {"result": None}]},
                {"$set": {"state": "queued", "request_id": self.request_id, "result": None, "notified": False}},
            )
        except Exception:
            # The write may have succeeded. Keep maintenance enabled until the watcher can reconcile it.
            log.exception("Update request outcome uncertain")
            await self.bot.send(update, "Update request ka result uncertain hai. /updatestatus se check karein.")
            return
        if not result.matched_count:
            self.maintenance = False
            self.request_id = None
            await self.bot.send(update, "Updater offline hai, update chal raha hai, ya pichla result pending hai. /updatestatus se check karein.")
            return
        await self.bot.send(update, "🔄 Update request bhej di. Build aur restart ke waqt bot kuch der unavailable ho sakta hai.")

    async def setup(self, update, ctx):
        if not update.effective_chat or update.effective_chat.type != "private":
            await self.bot.send(update, "👑 /updatesetup owner ki private chat mein use karein.")
            return
        state = "Not checked"
        if enabled():
            try:
                doc = await self.collection.find_one({"_id": ID})
                if doc and doc.get("requires_manual_repair"):
                    state = "Repair required"
                elif doc and doc.get("heartbeat_ms", 0) >= now_ms() - 30000:
                    state = "Online"
                else:
                    state = "Offline"
            except Exception:
                state = "Database check failed"
        text = (
            "🛠 <b>Updater setup</b>\n"
            f"Bot setting: <b>{'Enabled' if enabled() else 'Disabled'}</b>\n"
            f"Host worker: <b>{state}</b>\n\n"
            "Linux VPS + Docker Compose par repo folder mein:\n"
            "1. <code>backend/.env</code> mein <code>MEGABOT_UPDATER_ENABLED=true</code> set karein.\n"
            "2. <code>docker compose up -d --build</code>\n"
            "3. <code>python3 scripts/install_updater.py</code>\n\n"
            "Custom <code>BACKEND_ENV_FILE</code> ho to wahi file edit karein.\n"
            "Phir /updatestatus check karein. Current tracking branch update hoti hai; "
            "server par <code>git branch --show-current</code> aur "
            "<code>git rev-parse --abbrev-ref @{upstream}</code> se verify karein.\n"
            "Render/Railway jaise platforms par host updater available hona zaroori hai."
        )
        await self.bot.send(update, text, reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton('🔄 Dobara check', callback_data='upsetup:check')]
        ]))

    async def setup_callback(self, update, ctx):
        query = update.callback_query
        if not update.effective_user or not self.bot.is_owner(update) or not update.effective_chat or update.effective_chat.type != 'private':
            await query.answer('Owner ki private chat only.', show_alert=True)
            return
        await query.answer()
        await self.setup(update, ctx)

    async def status(self, update, ctx):
        if not update.effective_chat or update.effective_chat.type != "private":
            await self.bot.send(update, "👑 /updatestatus sirf owner ki private chat mein use karein.")
            return
        if not enabled():
            await self.bot.send(update, "Updater configured nahi hai.")
            return
        doc = await self.collection.find_one({"_id": ID})
        if self.maintenance and self.request_id and (not doc or doc.get("request_id") != self.request_id):
            await self.bot.send(update, "Update request ka result uncertain hai. Server par updater aur deployment check karein.")
        elif doc and doc.get("requires_manual_repair"):
            await self.bot.send(update, "Pichla update uncertain hai. Server par deployment repair karein, phir updater reset karein.")
        elif not doc or doc.get("heartbeat_ms", 0) < now_ms() - 30000:
            await self.bot.send(update, "Updater offline hai. Server par updater service check karein; update ka result uncertain ho sakta hai.")
        elif doc.get("state") in ACTIVE:
            await self.bot.send(update, "🔄 Update " + ("queue mein hai." if doc["state"] == "queued" else "chal raha hai."))
        else:
            await self.bot.send(update, RESULTS.get(doc.get("result"), "Updater ready hai."))

    async def resume(self, application):
        if not enabled():
            return
        # Conservatively pause operations until the persisted state has been read.
        self.maintenance = True
        await self.reconcile(application)
        self.task = asyncio.create_task(self.watch(application))

    async def reconcile(self, application):
        try:
            doc = await self.collection.find_one({"_id": ID})
            if not doc:
                if not self.request_id:
                    self.maintenance = False
                return
            if self.request_id and doc.get("request_id") != self.request_id:
                # An uncertain write could still arrive after this read; never release the reservation.
                return
            if doc.get("state") in ACTIVE:
                self.maintenance = True
                self.request_id = doc.get("request_id")
                return
            self.maintenance = bool(doc.get("requires_manual_repair"))
            self.request_id = doc.get("request_id") if self.maintenance else None
            if doc.get("result") and not doc.get("notified", True):
                await application.bot.send_message(self.bot.owner_id, RESULTS.get(doc["result"], RESULTS["unexpected"]))
                await self.collection.update_one({"_id": ID, "request_id": doc.get("request_id"), "state": {"$nin": list(ACTIVE)}}, {"$set": {"notified": True}})
        except Exception:
            log.warning("Unable to reconcile update status", exc_info=True)

    async def watch(self, application):
        while True:
            await asyncio.sleep(5)
            await self.reconcile(application)

    async def stop(self):
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass
