import uuid
from datetime import datetime, timezone



def now_iso():
    return datetime.now(timezone.utc).isoformat()


class Store:
    """MongoDB persistence for per-user settings, jobs and logs. MEGA credentials are never stored."""

    def __init__(self, db):
        self.db = db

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

    async def add_job(self, doc):
        doc = dict(doc, id=str(uuid.uuid4()), created_at=now_iso())
        await self.db.rename_jobs.insert_one(dict(doc))
        return doc

    async def log(self, level, msg):
        await self.db.bot_logs.insert_one({"id": str(uuid.uuid4()), "ts": now_iso(), "level": level, "msg": msg})
