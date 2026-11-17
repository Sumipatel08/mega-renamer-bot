import asyncio
import logging
import os

from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

from .bot import build_application, owner_from_env
from .store import Store

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)


def main():
    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    store = Store(db, os.environ["SESSION_SECRET"])
    asyncio.get_event_loop().run_until_complete(store.ensure_indexes())
    app = build_application(os.environ["TELEGRAM_BOT_TOKEN"], store, owner_from_env())
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
