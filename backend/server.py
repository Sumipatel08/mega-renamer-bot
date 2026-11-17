import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from fastapi import APIRouter, FastAPI, Query
from motor.motor_asyncio import AsyncIOMotorClient
from starlette.middleware.cors import CORSMiddleware

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

from megabot.bot import COMMANDS, build_application  # noqa: E402
from megabot.store import Store  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)
logging.getLogger("httpx").setLevel(logging.WARNING)

client = AsyncIOMotorClient(os.environ["MONGO_URL"])
db = client[os.environ["DB_NAME"]]
store = Store(db, os.environ["SESSION_SECRET"])
state = {"running": False, "username": None, "started_at": None, "error": None}


async def start_bot():
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token or os.environ.get("RUN_BOT", "true").lower() != "true":
        state["error"] = "TELEGRAM_BOT_TOKEN not configured" if not token else "RUN_BOT disabled"
        return None
    try:
        tg = build_application(token, store)
        await tg.initialize()
        await tg.start()
        await tg.updater.start_polling(drop_pending_updates=True)
        me = await tg.bot.get_me()
        state.update(running=True, username=me.username, started_at=datetime.now(timezone.utc).isoformat(), error=None)
        await store.log("INFO", f"Bot @{me.username} started polling")
        return tg
    except Exception as e:
        state["error"] = str(e)
        logger.exception("bot failed to start")
        await store.log("ERROR", f"Bot failed to start: {e}")
        return None


@asynccontextmanager
async def lifespan(_app):
    await store.ensure_indexes()
    tg = await start_bot()
    yield
    if tg:
        await tg.updater.stop()
        await tg.stop()
        await tg.shutdown()
    client.close()


app = FastAPI(lifespan=lifespan)
api = APIRouter(prefix="/api")


@api.get("/")
async def root():
    return {"message": "MEGA Bulk Renamer Bot API"}


@api.get("/status")
async def status():
    return dict(state, token_configured=bool(os.environ.get("TELEGRAM_BOT_TOKEN")))


@api.get("/stats")
async def stats():
    agg = await db.rename_jobs.aggregate([
        {"$match": {"mode": {"$ne": "undo"}}},
        {"$group": {"_id": None, "jobs": {"$sum": 1}, "renamed": {"$sum": "$ok"}, "failed": {"$sum": "$failed"},
                    "avg_speed": {"$avg": "$speed"}, "max_speed": {"$max": "$speed"}}},
    ]).to_list(1)
    a = agg[0] if agg else {}
    return {
        "users": await db.bot_users.count_documents({}),
        "active_users": await db.bot_users.count_documents({"logged_in": True}),
        "jobs": a.get("jobs", 0),
        "renamed": a.get("renamed", 0),
        "failed": a.get("failed", 0),
        "avg_speed": round(a.get("avg_speed") or 0, 1),
        "max_speed": round(a.get("max_speed") or 0, 1),
    }


@api.get("/jobs")
async def jobs(limit: int = Query(50, ge=1, le=200)):
    return await db.rename_jobs.find({}, {"_id": 0, "undo": 0}).sort("created_at", -1).to_list(limit)


@api.get("/logs")
async def logs(limit: int = Query(100, ge=1, le=500)):
    return await db.bot_logs.find({}, {"_id": 0}).sort("ts", -1).to_list(limit)


@api.get("/commands")
async def commands():
    return [{"command": c, "description": d} for c, d in COMMANDS]


app.include_router(api)
app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)
