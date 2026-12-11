"""Private encrypted Telegram inbox for Manager users."""
import asyncio
import html
import io
import uuid
from datetime import datetime, timezone

from motor.motor_asyncio import AsyncIOMotorGridFSBucket
from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as K

from .client import MegaError
from .upload import upload_bytes

# Telegram's hosted Bot API limits bot file downloads to 20 MB.
MAX_BYTES = 20_000_000
PAGE_SIZE = 8


def valid_name(name):
    return isinstance(name, str) and bool(name.strip()) and len(name) <= 200 and not any(c in name for c in ('/', '\\', '\x00', '\n', '\r')) and name.strip() not in ('.', '..')


class Inbox:
    def __init__(self, manager):
        self.manager = manager
        self.store = manager.renamer.store
        self.items = self.store.db.telegram_inbox
        self.bucket = AsyncIOMotorGridFSBucket(self.store.db, bucket_name="inbox_blobs")
        self.uid = manager.user_id

    async def item(self, ident):
        return await self.items.find_one({"_id": ident, "user_id": self.uid})

    async def payload(self, item):
        output = io.BytesIO()
        await self.bucket.download_to_stream(item["blob"], output)
        return self.store.fernet.decrypt(output.getvalue())

    async def save(self, update, name, content, kind):
        msg = update.effective_message
        if len(content) > MAX_BYTES:
            await msg.reply_text("File 20 MB se badi hai; Telegram Bot API se download nahi kar sakta.")
            return
        source_id = getattr(msg, "message_id", None)
        source_chat = getattr(update.effective_chat, "id", self.uid)
        source = {"user_id": self.uid, "source_chat": source_chat, "source_message": source_id}
        if source_id is not None and await self.items.find_one(source):
            await msg.reply_text("Yeh message pehle se /inbox mein saved hai.")
            return
        name = name if valid_name(name) else "file"
        blob = await self.bucket.upload_from_stream("encrypted", self.store.fernet.encrypt(content))
        item = {"_id": uuid.uuid4().hex, "user_id": self.uid, "name": name, "kind": kind,
                "size": len(content), "blob": blob, "upload_state": "saved",
                "created_at": datetime.now(timezone.utc).isoformat()}
        if source_id is not None:
            item.update(source)
        try:
            await self.items.insert_one(item)
        except Exception:
            await self.bucket.delete(blob)
            raise
        text, kb = self.card(item)
        await msg.reply_text(text, parse_mode="HTML", reply_markup=kb)
        state = await self.manager.get_state()
        target = state.get("inbox_auto")
        if isinstance(target, dict):
            await self.upload(update, item, target=target)

    async def save_text(self, update, text):
        await self.save(update, "message.txt", text.encode("utf-8"), "text")

    async def save_media(self, update, ctx):
        msg = update.effective_message
        photo = getattr(msg, "photo", None)
        fields = ("document", "video", "audio", "voice", "animation", "video_note", "sticker")
        selected = next(((field, getattr(msg, field, None)) for field in fields if getattr(msg, field, None) is not None), (None, None))
        field, media = selected
        if media is None and photo:
            media = photo[-1]
        if media is None:
            return
        size = getattr(media, "file_size", None)
        if size is not None and size > MAX_BYTES:
            await msg.reply_text("File 20 MB se badi hai; Telegram Bot API se download nahi kar sakta.")
            return
        try:
            remote = await ctx.bot.get_file(media.file_id)
            if remote.file_size is not None and remote.file_size > MAX_BYTES:
                await msg.reply_text("File 20 MB se badi hai; Telegram Bot API se download nahi kar sakta.")
                return
            content = bytes(await remote.download_as_bytearray())
        except Exception:
            await msg.reply_text("Telegram se file download nahi hui. Dobara bhejein.")
            return
        default = {"video": "video.mp4", "audio": "audio.mp3", "voice": "voice.ogg", "animation": "animation.mp4", "video_note": "video.mp4", "sticker": "sticker.webp"}.get(field, "photo.jpg" if photo and media is photo[-1] else "telegram-file")
        if field == "sticker" and getattr(media, "is_animated", False):
            default = "sticker.tgs"
        elif field == "sticker" and getattr(media, "is_video", False):
            default = "sticker.webm"
        await self.save(update, getattr(media, "file_name", None) or default, content, "media")

    @staticmethod
    def card(item):
        state = {"saved": "Saved", "uploading": "Upload in progress / result uncertain", "uploaded": "MEGA par uploaded", "uncertain": "Upload result uncertain"}.get(item.get("upload_state"), "Saved")
        ident = item["_id"]
        buttons = [[B("✏️ Rename", callback_data=f"ib:r:{ident}"), B("☁️ MEGA upload", callback_data=f"ib:u:{ident}")],
                   [B("📥 Open", callback_data=f"ib:o:{ident}"), B("🤖 Auto-add", callback_data=f"ib:a:{ident}")],
                   [B("📣 Promo file chunein", callback_data=f"ib:f:{ident}")],
                   [B("🗑 Delete", callback_data=f"ib:x:{ident}"), B("📋 Inbox", callback_data="ib:p:0")]]
        if item.get("upload_state") in ("uploading", "uncertain"):
            buttons.append([B("🔄 Result check karke retry unlock", callback_data=f"ib:z:{ident}")])
        return (f"📥 <b>Inbox item</b>\n📄 <code>{html.escape(item['name'])}</code>\n"
                f"📦 {item['size']} bytes · {state}", K(buttons))

    async def listing(self, page):
        count = await self.items.count_documents({"user_id": self.uid})
        pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)
        page = min(max(page, 0), pages - 1)
        rows = await self.items.find({"user_id": self.uid}, {"name": 1}).sort("created_at", -1).skip(page * PAGE_SIZE).limit(PAGE_SIZE).to_list(PAGE_SIZE)
        buttons = [[B(row["name"][:45], callback_data=f"ib:v:{row['_id']}")] for row in rows]
        nav = []
        if page:
            nav.append(B("⬅️", callback_data=f"ib:p:{page - 1}"))
        if page + 1 < pages:
            nav.append(B("➡️", callback_data=f"ib:p:{page + 1}"))
        if nav:
            buttons.append(nav)
        return (f"📥 <b>Saved inbox</b> · {page + 1}/{pages}\n" + ("Item chunein." if rows else "Abhi inbox khali hai. Text, image ya file bhejein."), K(buttons) if buttons else None)

    async def set_auto(self, update, enabled):
        if not enabled:
            await self.manager.set_state(inbox_auto=None)
            await update.effective_chat.send_message("🤖 Inbox auto-add OFF.")
            return
        account = await self.manager.active_account()
        if not account:
            await update.effective_chat.send_message("Pehle /addaccount aur /folders se destination select karein.")
            return
        try:
            client = await self.manager.account_client(account)
            tree = await client.fetch_tree()
            folder = account.get("save_folder") or tree.root
            if not folder or (folder != tree.root and (folder not in tree.nodes or tree.nodes[folder].is_file)):
                raise ValueError("Folder unavailable")
        except Exception:
            await update.effective_chat.send_message("Selected MEGA account ya folder access nahi hua. /accounts aur /folders check karein.")
            return
        await self.manager.set_state(inbox_auto={"account": account["id"], "folder": folder})
        await update.effective_chat.send_message("🤖 Auto-add ON: naye inbox items selected MEGA account aur folder mein upload honge. Band karne ke liye /inboxauto off.")

    async def upload(self, update, item, target=None):
        chat = update.effective_chat
        account = await self.manager.get_account(target["account"]) if target else await self.manager.active_account()
        if not account:
            await chat.send_message("Pehle /addaccount aur /accounts se MEGA account select karein.")
            return
        if item.get("upload_state") in ("uploading", "uncertain"):
            await chat.send_message("Pichle upload ka result uncertain hai. MEGA folder check karein; automatic retry nahi hoga.")
            return
        if item.get("upload_state") == "uploaded":
            await chat.send_message("Yeh item pehle se MEGA par uploaded hai.")
            return
        try:
            content = await self.payload(item)
            client = await self.manager.account_client(account)
            tree = await client.fetch_tree()
            folder = target["folder"] if target else (account.get("save_folder") or tree.root)
            if not folder or (folder != tree.root and (folder not in tree.nodes or tree.nodes[folder].is_file)):
                raise ValueError("Destination unavailable")
        except Exception:
            await chat.send_message("Item ya selected MEGA folder access nahi hua. SESSION_SECRET, /accounts aur /folders check karein.")
            return
        result = await self.items.update_one({"_id": item["_id"], "user_id": self.uid, "upload_state": "saved"}, {"$set": {"upload_state": "uploading"}})
        if not result.modified_count:
            await chat.send_message("Upload already started hai. /inbox check karein.")
            return
        try:
            handle = await upload_bytes(client, content, item["name"], folder)
            await self.items.update_one({"_id": item["_id"], "user_id": self.uid}, {"$set": {"upload_state": "uploaded", "mega_handle": handle}})
        except asyncio.CancelledError:
            await asyncio.shield(self.items.update_one({"_id": item["_id"], "user_id": self.uid}, {"$set": {"upload_state": "uncertain"}}))
            raise
        except Exception:
            await asyncio.shield(self.items.update_one({"_id": item["_id"], "user_id": self.uid}, {"$set": {"upload_state": "uncertain"}}))
            await chat.send_message("Upload confirm nahi hua. MEGA folder check karein; automatic retry nahi hoga.")
            return
        await chat.send_message("✅ Item selected MEGA folder mein upload ho gaya.")

    async def button(self, update, ctx):
        q = update.callback_query
        _, action, value = q.data.split(":", 2)
        await q.answer()
        if action == "p":
            text, kb = await self.listing(int(value))
            await q.edit_message_text(text, parse_mode="HTML", reply_markup=kb)
            return
        item = await self.item(value)
        if not item:
            await q.message.reply_text("Item nahi mila. /inbox dobara kholein.")
            return
        if action == "v":
            text, kb = self.card(item)
            await q.edit_message_text(text, parse_mode="HTML", reply_markup=kb)
        elif action == "r":
            await self.manager.set_state(inbox_rename_id=value)
            await q.message.reply_text("Naya filename bhejein. Cancel: /cancelinbox")
        elif action == "u":
            await self.upload(update, item)
        elif action == "o":
            try:
                content = await self.payload(item)
                await q.message.reply_document(document=io.BytesIO(content), filename=item["name"])
            except Exception:
                await q.message.reply_text("Item khol nahi paaye. Original SESSION_SECRET check karein.")
        elif action == "a":
            enabled = not bool((await self.manager.get_state()).get("inbox_auto"))
            await self.set_auto(update, enabled)
        elif action == "f":
            await self.manager.set_state(promotion_item_id=value)
            await q.message.reply_text("📣 Promo file set ho gayi. Har agle MEGA link ke saath add hogi. Settings: /promo")
        elif action == "x":
            selected = (await self.manager.get_state()).get("promotion_item_id") == value
            await q.edit_message_text("Inbox item delete karein?" + (" Isse promo setting bhi band hogi." if selected else ""), reply_markup=K([[B("Haan, delete", callback_data=f"ib:d:{value}"), B("Nahi", callback_data=f"ib:v:{value}")]]))
        elif action == "z" and item.get("upload_state") in ("uploading", "uncertain"):
            await q.edit_message_text("MEGA folder check kiya? Agar file wahan hai, retry se duplicate ban sakta hai.", reply_markup=K([[B("Check kiya, retry unlock", callback_data=f"ib:y:{value}"), B("Nahi", callback_data=f"ib:v:{value}")]]))
        elif action == "y":
            result = await self.items.update_one({"_id": value, "user_id": self.uid, "upload_state": {"$in": ["uploading", "uncertain"]}}, {"$set": {"upload_state": "saved"}})
            await q.edit_message_text("Retry unlock hua. Upload ke liye /inbox kholein." if result.modified_count else "Item state badal gayi. /inbox dobara kholein.")
        elif action == "d":
            try:
                await self.bucket.delete(item["blob"])
                await self.items.delete_one({"_id": value, "user_id": self.uid})
                if (await self.manager.get_state()).get("promotion_item_id") == value:
                    await self.manager.set_state(promotion_item_id=None)
            except Exception:
                await q.message.reply_text("Item delete confirm nahi hua. /inbox check karein.")
                return
            await q.edit_message_text("Inbox item delete ho gaya. MEGA file par koi change nahi hua.")
