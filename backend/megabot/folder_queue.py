"""Durable, private automatic-folder requests. Started jobs are never replayed."""
import hashlib
import re
import uuid

from .store import now_iso


class FolderQueue:
    def __init__(self, manager):
        self.manager = manager

    @property
    def items(self):
        return self.manager.renamer.store.db.folder_queue

    @property
    def fernet(self):
        return self.manager.renamer.store.fernet

    def label(self, doc):
        try:
            url = self.fernet.decrypt(doc["url_enc"].encode()).decode()
            match = re.search(r"(?:/folder/|#F!)([\w-]+)", url, re.I)
            return match.group(1)[:16] if match else "folder"
        except Exception:
            return "link unavailable"

    async def enqueue(self, update, links):
        message_id = getattr(update.effective_message, "message_id", None)
        chat_id = getattr(update.effective_chat, "id", None)
        source = f"{self.manager.user_id}:{chat_id}:{message_id}" if isinstance(chat_id, int) and isinstance(message_id, int) else uuid.uuid4().hex
        batch = hashlib.sha256(source.encode()).hexdigest()
        result = {}
        for index, url in links:
            item_id = hashlib.sha256(f"{source}:{index}".encode()).hexdigest()[:24]
            doc = {"_id": item_id, "user_id": self.manager.user_id, "batch": batch,
                   "index": index, "created_at": now_iso(), "state": "queued",
                   "origin": self.manager.queue_run_id,
                   "url_enc": self.fernet.encrypt(url.encode()).decode()}
            await self.items.update_one({"_id": item_id, "user_id": self.manager.user_id}, {"$setOnInsert": doc}, upsert=True)
            result[index] = item_id
        return result

    async def has_interrupted(self, *, ignore_live=False):
        # Claims only happen while the per-user operation lock is held. Any
        # remaining running row at this point has an uncertain outcome.
        states = [{"state": "uncertain"}, {"state": "running"}]
        if ignore_live and self.manager.lock.locked():
            states[1]["run_id"] = {"$ne": self.manager.queue_run_id}
        return bool(await self.items.find_one({"user_id": self.manager.user_id, "$or": states}))

    async def claim(self, item_id):
        if await self.has_interrupted():
            return None
        doc = await self.items.find_one({"_id": item_id, "user_id": self.manager.user_id, "state": "queued"})
        if not doc:
            return None
        oldest = await self.items.find_one({"user_id": self.manager.user_id, "state": "queued"},
                                           sort=[("created_at", 1), ("index", 1)])
        if not oldest or oldest["_id"] != item_id:
            return None
        # Decode before claiming. A changed/missing key must never trigger an operation.
        url = self.fernet.decrypt(doc["url_enc"].encode()).decode()
        result = await self.items.update_one(
            {"_id": item_id, "user_id": self.manager.user_id, "state": "queued"},
            {"$set": {"state": "running", "run_id": self.manager.queue_run_id}},
        )
        return url if result.modified_count else None

    async def finish(self, item_id, success):
        change = {"$set": {"state": "done" if success else "uncertain"}}
        if success:
            change["$unset"] = {"url_enc": ""}
        await self.items.update_one({"_id": item_id, "user_id": self.manager.user_id,
                                     "state": "running", "run_id": self.manager.queue_run_id}, change)
