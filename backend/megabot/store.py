import json
import uuid
from datetime import datetime, timezone

from cryptography.fernet import Fernet, InvalidToken


def now_iso():
    return datetime.now(timezone.utc).isoformat()


class Store:
    """MongoDB persistence. Only encrypted MEGA session tokens are stored, never passwords."""

    def __init__(self, db, secret):
        self.db = db
        self.fernet = Fernet(secret.encode())

    async def ensure_indexes(self):
        await self.db.bot_users.create_index("tg_id", unique=True)
        await self.db.rename_jobs.create_index([("created_at", -1)])
        await self.db.rename_jobs.create_index([("tg_id", 1), ("created_at", -1)])
        await self.db.bot_logs.create_index([("ts", -1)])

    async def get_user(self, tg_id):
        return await self.db.bot_users.find_one({"tg_id": tg_id}, {"_id": 0})

    async def update_user(self, tg_id, **fields):
        fields["updated_at"] = now_iso()
        await self.db.bot_users.update_one(
            {"tg_id": tg_id}, {"$set": fields, "$setOnInsert": {"created_at": now_iso()}}, upsert=True
        )

    async def save_session(self, tg_id, username, email, client):
        blob = json.dumps({"sid": client.sid, "mk": client.master_key, "uh": client.user_handle})
        await self.update_user(
            tg_id, username=username, email=email, logged_in=True,
            session=self.fernet.encrypt(blob.encode()).decode(), cwd=None,
        )

    def decode_session(self, user):
        try:
            return json.loads(self.fernet.decrypt(user["session"].encode()))
        except (InvalidToken, KeyError, TypeError):
            return None

    async def logout(self, tg_id):
        await self.db.bot_users.update_one({"tg_id": tg_id}, {"$set": {"logged_in": False}, "$unset": {"session": ""}})

    async def add_job(self, doc):
        doc = dict(doc, id=str(uuid.uuid4()), created_at=now_iso())
        await self.db.rename_jobs.insert_one(dict(doc))
        return doc

    async def last_undoable(self, tg_id):
        return await self.db.rename_jobs.find_one(
            {"tg_id": tg_id, "undone": {"$ne": True}, "mode": {"$ne": "undo"}, "ok": {"$gt": 0}},
            {"_id": 0}, sort=[("created_at", -1)],
        )

    async def mark_undone(self, job_id):
        await self.db.rename_jobs.update_one({"id": job_id}, {"$set": {"undone": True}})

    async def log(self, level, msg):
        await self.db.bot_logs.insert_one({"id": str(uuid.uuid4()), "ts": now_iso(), "level": level, "msg": msg})
