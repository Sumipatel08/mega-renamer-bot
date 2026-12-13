"""Route explicitly requested AI actions through the existing bot controls."""
import hashlib
import io
import json
import re
import uuid
from types import SimpleNamespace

from pymongo.errors import DuplicateKeyError
from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as K

from . import manager_service as ms
from .folder_assistant import FolderAssistant, explicit_negative, supplied_name
from .inbox import Inbox, valid_name

MANAGER = {
    "manager": "cmd_start", "accounts": "cmd_accounts", "credentials": "cmd_credentials",
    "folders": "cmd_folders", "status": "cmd_status", "jobsettings": "cmd_jobsettings",
    "autocreate": "cmd_autocreate", "cancelauto": "cmd_cancelauto", "queue": "cmd_queue",
    "newjob": "cmd_newjob", "verified": "cmd_verified", "resumejob": "cmd_resumejob",
    "cancelnewaccount": "cmd_cancelnewaccount", "newfolder": "cmd_newfolder", "auto": "cmd_auto",
    "search": "cmd_search", "saveprefix": "cmd_saveprefix", "renameactive": "cmd_renameactive",
    "inbox": "cmd_inbox", "cancelinbox": "cmd_cancelinbox", "inboxauto": "cmd_inboxauto",
    "promo": "cmd_promo", "promoname": "cmd_promoname", "wallpaper": "cmd_wallpaper",
    "assistant": "cmd_assistant",
}
USER = {"start", "help", "id", "prefix", "settings", "folder", "swap", "rename", "undo", "logout"}
OWNER = {"auth", "unauth", "users", "stats", "update", "updatestatus", "updatesetup"}
CREDENTIAL_HELP = {"login", "addaccount", "newaccount", "savecredentials"}
SELECTORS = {"select_account", "remove_account", "open_folder", "delete_folder", "share_folder",
             "select_folder", "move_folder", "rename_folder", "open_file", "delete_file", "share_file", "move_file",
             "rename_file", "open_inbox", "delete_inbox", "upload_inbox", "select_promo", "rename_inbox"}
JOB_SETTINGS = {"job_root": "root", "job_folders": "folders", "job_files": "files", "job_keep_original": "keep_original"}
COMMANDS = set(MANAGER) | USER | OWNER | CREDENTIAL_HELP | SELECTORS | set(JOB_SETTINGS)
TEXT_ARGS = {"prefix", "newfolder", "search", "saveprefix", "promoname"} | (SELECTORS - {"move_folder", "rename_folder", "move_file", "rename_file"})
READ_ONLY = {"manager", "accounts", "credentials", "folders", "status", "jobsettings", "inbox",
             "promo", "wallpaper", "start", "help", "id", "settings", "users", "stats", "updatestatus",
             "updatesetup", "open_folder", "open_file", "open_inbox"}


class ContextProxy:
    def __init__(self, original, args):
        self.original = original
        self.args = args

    def __getattr__(self, name):
        return getattr(self.original, name)


class MessageProxy:
    def __init__(self, original, text):
        self.original = original
        self.text = text

    def __getattr__(self, name):
        return getattr(self.original, name)


class UpdateProxy:
    def __init__(self, original, text):
        self.original = original
        self.message = MessageProxy(original.message, text)
        self.effective_message = self.message

    def __getattr__(self, name):
        return getattr(self.original, name)


class ConfirmationQuery:
    def __init__(self, message, data):
        self.message = message
        self.data = data

    async def answer(self, *args, **kwargs):
        return None

    async def edit_message_text(self, text, **kwargs):
        return await self.message.edit_text(text, **kwargs)


class ConfirmationUpdate:
    def __init__(self, original, message, data):
        self.original = original
        self.callback_query = ConfirmationQuery(message, data)
        self.effective_message = message
        self.message = None

    def __getattr__(self, name):
        return getattr(self.original, name)


def bool_requested(text, value):
    if explicit_negative(text):
        return False
    if re.search(r"(?i)\?|\b(?:status|batao|check|hai|kya)\b|क्या|बताओ", text) and not re.search(
            r"(?i)\b(?:on|off|chalu|band|enable|disable)\s+(?:karo|kar|karein)\b|\bturn\s+(?:on|off)\b|(?:चालू|बंद)\s*करो", text):
        return False
    aliases = {
        "on": r"\b(?:on|enable|enabled|activate|chalu|shuru|start)\b|चालू|शुरू",
        "off": r"\b(?:off|disable|disabled|band|stop)\b|बंद|रोको",
        "toggle": r"\b(?:toggle|palat)\b|\bswitch\s+(?:karo|kar|karein)\b|टॉगल",
    }
    return value in aliases and bool(re.search(aliases[value], text, re.I))


def arguments(name, raw, text):
    """Reject arguments the model cannot trace to the user's own message."""
    raw = raw.strip() if isinstance(raw, str) else ""
    lower = raw.lower()
    if name in {"folder", "swap", "auto", "autocreate", "inboxauto"} | set(JOB_SETTINGS):
        return [lower] if bool_requested(text, lower) else None
    if name == "assistant":
        if not raw:
            return []
        return [lower] if bool_requested(text, lower) or (lower == "cancel" and re.search(r"\bcancel\b", text, re.I)) else None
    if name == "saveprefix" and lower == "off":
        return ["off"] if bool_requested(text, "off") else None
    if name == "promo" and lower == "off":
        return ["off"] if bool_requested(text, "off") else None
    if name == "newjob":
        if not raw:
            return []
        return [lower] if lower in ("all", "files", "root") and supplied_name(lower, [text.casefold()]) else None
    if name == "queue":
        if not raw:
            return []
        pieces = raw.split()
        if pieces[0] == "resume" and len(pieces) == 1 and re.search(r"\b(?:resume|continue|chalao)\b|जारी", text, re.I):
            return pieces
        if len(pieces) == 2 and pieces[0] in ("discard", "resolve") and re.fullmatch(r"[0-9a-f]{24}", pieces[1]) and supplied_name(pieces[1], [text.casefold()]) and supplied_name(pieces[0], [text.casefold()]):
            return pieces
        return None
    if name in ("auth", "unauth"):
        return [raw] if raw.isdigit() and supplied_name(raw, [text.casefold()]) else None
    if name in ("move_folder", "rename_folder", "move_file", "rename_file"):
        try:
            value = json.loads(raw)
            if set(value) == {"from", "to"} and all(isinstance(value[k], str) and value[k] and supplied_name(value[k], [text.casefold()]) for k in ("from", "to")):
                return [value["from"], value["to"]]
        except (ValueError, TypeError):
            pass
        return None
    if name in TEXT_ARGS:
        return [raw] if raw and len(raw) <= 200 and supplied_name(raw, [text.casefold()]) else None
    return [] if not raw else None


def explicit_owner_action(name, text):
    if name != "update":
        return True
    # A question about update status must not restart the deployment.
    return bool(re.search(r"(?i)\b(?:update|upgrade)\b", text) and
                re.search(r"(?i)\b(?:karo|kar|karein|chalao|run|start|install|now)\b|करो|चलाओ", text) and
                not re.search(r"(?i)\b(?:status|progress|check)\b", text))


async def dispatch(manager, update, ctx, command):
    chat, bot = update.effective_chat, manager.renamer
    name = command.name
    state = await manager.get_state()
    if not FolderAssistant.enabled(state) or not FolderAssistant.configured():
        await chat.send_message("AI assistant band hai; action start nahi hua.")
        return
    if name in OWNER and update.effective_user.id != bot.owner_id:
        await chat.send_message("👑 Yeh action sirf owner kar sakta hai.")
        return
    if name in OWNER and not explicit_owner_action(name, update.message.text):
        await chat.send_message("Update start karna hai to clearly 'update karo' likhein; abhi koi change nahi hua.")
        return
    if name in CREDENTIAL_HELP:
        syntax = {"login": "/login email password [2fa]", "addaccount": "/addaccount email password [2fa]",
                  "newaccount": "/newaccount email password", "savecredentials": "/savecredentials email password"}[name]
        await chat.send_message(f"Credentials private command se dein: {syntax}. Password AI ko mat bhejein.")
        return
    if name not in READ_ONLY and explicit_negative(update.message.text):
        await chat.send_message("Request mein mana kiya hai; koi change nahi hua. Zarurat ho to clearly dobara likhein.")
        return
    args = arguments(name, command.argument, update.message.text)
    if args is None:
        if isinstance(command.argument, str) and command.argument.strip():
            await chat.send_message("Action clearly samajh nahi aaya; koi change nahi hua. Kripya request dobara likhein.")
            return
        async def ask(req, context):
            await FolderAssistant(manager).save_command_pending(name)
            await req.effective_chat.send_message("Action ke liye exact naam ya ON/OFF clearly likhein; koi change nahi hua. Cancel: /assistant cancel.")
        await manager.guard(ask)(update, ctx)
        return
    cleared = False
    async def clear_pending(req, context):
        nonlocal cleared
        await manager.set_state(assistant_pending=None, assistant_command_pending=None)
        cleared = True
    await manager.guard(clear_pending)(update, ctx)
    if not cleared:
        return
    if name not in READ_ONLY:
        source_id = getattr(update.effective_message, "message_id", None)
        chat_id = getattr(chat, "id", None)
        source = f"{manager.user_id}:{chat_id}:{source_id}" if isinstance(chat_id, int) and isinstance(source_id, int) else uuid.uuid4().hex
        action_id = hashlib.sha256(source.encode()).hexdigest()
        try:
            await bot.store.db.assistant_actions.insert_one({"_id": action_id, "user_id": manager.user_id, "state": "running"})
        except DuplicateKeyError:
            await chat.send_message("Yeh instruction pehle receive hua tha. Result check karein; automatic retry nahi hogi.")
            return
        except Exception:
            await chat.send_message("Instruction record nahi hua; action shuru nahi kiya.")
            return
    else:
        action_id = None
    outcome = "uncertain"
    try:
        await perform(manager, update, ContextProxy(ctx, args), name, args)
        outcome = "processed"
    except Exception:
        await chat.send_message("Action ka result confirm nahi hua. Status check karein; automatic retry nahi hogi.")
        return
    finally:
        if action_id:
            try:
                await bot.store.db.assistant_actions.update_one({"_id": action_id, "user_id": manager.user_id}, {"$set": {"state": outcome}})
            except Exception:
                pass


async def dispatch_confirmation(manager, update, ctx, confirmation):
    chat, bot = update.effective_chat, manager.renamer
    if not FolderAssistant.enabled(await manager.get_state()) or not FolderAssistant.configured():
        await chat.send_message("AI assistant band hai; confirmation start nahi hui.")
        return
    source_id = getattr(update.effective_message, "message_id", None)
    chat_id = getattr(chat, "id", None)
    source = f"{manager.user_id}:{chat_id}:{source_id}" if isinstance(chat_id, int) and isinstance(source_id, int) else uuid.uuid4().hex
    action_id = hashlib.sha256(source.encode()).hexdigest()
    try:
        await bot.store.db.assistant_actions.insert_one({"_id": action_id, "user_id": manager.user_id, "state": "running"})
    except DuplicateKeyError:
        await chat.send_message("Yeh confirmation pehle receive hui thi. Result check karein; automatic retry nahi hogi.")
        return
    except Exception:
        await chat.send_message("Confirmation record nahi hui; action shuru nahi kiya.")
        return
    proxy = ConfirmationUpdate(update, confirmation.message, confirmation.data)
    outcome = "uncertain"
    try:
        if confirmation.data.startswith("rp:"):
            await bot.on_rename_review(proxy, ContextProxy(ctx, []))
        elif confirmation.data.startswith("ib:"):
            await manager.guard(manager.on_inbox_button)(proxy, ContextProxy(ctx, []))
        elif confirmation.data.startswith("cred:"):
            await manager.guard(manager.on_credential_button)(proxy, ContextProxy(ctx, []))
        else:
            await manager.guard(manager.on_button)(proxy, ContextProxy(ctx, []))
        outcome = "processed"
    except Exception:
        await chat.send_message("Confirmation ka result confirm nahi hua. Status check karein; automatic retry nahi hogi.")
    finally:
        try:
            await bot.store.db.assistant_actions.update_one({"_id": action_id, "user_id": manager.user_id}, {"$set": {"state": outcome}})
        except Exception:
            pass


async def perform(manager, update, ctx, name, args):
    bot, chat = manager.renamer, update.effective_chat
    if name in SELECTORS:
        async def selected(req, context):
            await select(manager, req, context, name, args)
        return await manager.guard(selected)(update, ctx)
    if name in JOB_SETTINGS:
        async def job_setting(req, context):
            key = JOB_SETTINGS[name]
            current = await manager.keep_original_names() if key == "keep_original" else (await manager.job_settings())[key]
            desired = not current if args[0] == "toggle" else args[0] == "on"
            if key == "keep_original":
                await manager.set_state(job_keep_original=desired, job_name_mode_version=1)
            else:
                await manager.db.bot_state.update_one({"_id": "owner"}, {"$set": {f"job_rename.{key}": desired}}, upsert=True)
            await req.effective_chat.send_message(f"Job setting {key}: {'ON' if desired else 'OFF'}.")
        return await manager.guard(job_setting)(update, ctx)
    if name in ("folder", "swap", "auto"):
        desired = args[0]
        if name == "auto":
            async def set_auto(req, context):
                if desired == "toggle":
                    return await manager.cmd_auto(req, context)
                await manager.set_state(auto_switch=desired == "on")
                await req.message.reply_text(f"Auto switch {desired.upper()}.")
            return await manager.guard(set_auto)(update, ctx)
        field, label = ("folders", "📂 Folder Rename") if name == "folder" else ("swap", "🔁 Swap Mode")
        if desired != "toggle":
            async def set_user_setting(req, context):
                values = {field: desired == "on"}
                if field == "swap":
                    values["name_mode_version"] = 1
                await bot.store.update_user(req.effective_user.id, **values)
                await bot.send(req, f"{label}: {desired.upper()}")
            return await bot.guard(set_user_setting)(update, ctx)
        return await bot.guard(bot.toggle(field, label))(update, ctx)
    if name in ("autocreate", "inboxauto") and args == ["toggle"]:
        async def toggle_manager(req, context):
            state = await manager.get_state()
            current = bool(state.get("auto_create" if name == "autocreate" else "inbox_auto"))
            next_context = ContextProxy(context, ["off" if current else "on"])
            await getattr(manager, MANAGER[name])(req, next_context)
        return await manager.guard(toggle_manager)(update, ctx)
    if name in MANAGER:
        return await manager.guard(getattr(manager, MANAGER[name]))(update, ctx)
    if name in OWNER:
        fn = {"update": bot.updater.request, "updatestatus": bot.updater.status,
              "updatesetup": bot.updater.setup}.get(name) or getattr(bot, name)
        return await bot.guard(fn, owner_only=True)(update, ctx)
    if name == "prefix":
        update = UpdateProxy(update, "/prefix " + args[0])
    fn = {"id": bot.my_id, "help": bot.start}.get(name) or getattr(bot, name)
    return await bot.guard(fn)(update, ctx)


async def select(manager, update, ctx, name, args):
    chat = update.effective_chat
    if name in ("select_account", "remove_account"):
        rows = await manager.db.mega_accounts.find({}, {"_id": 0}).to_list(100)
        matches = [row for row in rows if args[0].casefold() in (str(row.get("label", "")).casefold(), str(row.get("id", "")).casefold())]
        if len(matches) != 1:
            await chat.send_message("Account ka exact label ek baar likhein; /accounts se labels dekh sakte hain.")
            return
        acc = matches[0]
        if name == "select_account":
            await manager.set_state(active_account_id=acc["id"], moving=None, pending=None)
            await chat.send_message(f"✅ {acc['label']} account select hua.")
        else:
            kb = K([[B("Haan, hatao", callback_data=f"rx:{acc['id']}"), B("Nahi", callback_data="accs")]])
            await chat.send_message(f"{acc['label']} account aur saved credentials bot se hata dein? MEGA files waise hi rahengi. Button dabayein ya reply mein 'haan' / 'nahi' likhein.", reply_markup=kb)
        return
    if name in {"open_inbox", "delete_inbox", "upload_inbox", "select_promo", "rename_inbox"}:
        inbox = Inbox(manager)
        matches = await inbox.items.find({"user_id": manager.user_id, "name": {"$regex": "^" + re.escape(args[0]) + "$", "$options": "i"}}).limit(2).to_list(2)
        if len(matches) != 1:
            await chat.send_message("Inbox item ka exact aur unique filename likhein; /inbox se dekhein.")
            return
        item = matches[0]
        if name == "delete_inbox":
            selected = (await manager.get_state()).get("promotion_item_id") == item["_id"]
            kb = K([[B("Haan, delete", callback_data=f"ib:d:{item['_id']}"), B("Nahi", callback_data=f"ib:v:{item['_id']}")]])
            await chat.send_message("Inbox item delete karein?" + (" Isse promo setting bhi band hogi." if selected else "") + " Button dabayein ya reply mein 'haan' / 'nahi' likhein.", reply_markup=kb)
        elif name == "upload_inbox":
            await inbox.upload(update, item)
        elif name == "select_promo":
            await manager.set_state(promotion_item_id=item["_id"])
            await chat.send_message("📣 Promo file set ho gayi. Settings: /promo")
        elif name == "rename_inbox":
            await manager.set_state(inbox_rename_id=item["_id"])
            await chat.send_message("Naya filename bhejein. Cancel: /cancelinbox")
        else:
            try:
                content = await inbox.payload(item)
                await update.message.reply_document(document=io.BytesIO(content), filename=item["name"])
            except Exception:
                await chat.send_message("Item khol nahi paaye. Original SESSION_SECRET check karein.")
        return
    acc = await manager.active_account()
    if not acc:
        await chat.send_message("Pehle /accounts se MEGA account select karein.")
        return
    client = await manager.account_client(acc)
    tree = await client.fetch_tree()
    if not tree.root:
        await chat.send_message("Selected account ka Cloud Drive access nahi hua.")
        return
    root = SimpleNamespace(h=tree.root, name="Cloud Drive", p="")
    def folders(value):
        found = FolderAssistant.find_folders(tree, root.h, value)
        if root.name.casefold() == value.casefold():
            found.insert(0, root)
        return found
    file_action = name in {"open_file", "delete_file", "share_file", "move_file", "rename_file"}
    source = find_files(tree, root.h, args[0]) if file_action else folders(args[0])
    if len(source) != 1:
        await chat.send_message("File ya folder ka exact aur unique naam ya path likhein.")
        return
    node = source[0]
    if name in ("move_folder", "rename_folder", "move_file", "rename_file") and node.h == tree.root:
        await chat.send_message("Cloud Drive ko move ya rename nahi kar sakte.")
        return
    if name in ("move_folder", "move_file"):
        destination = folders(args[1])
        if len(destination) != 1:
            await chat.send_message("Destination ka exact aur unique folder naam likhein.")
            return
        await manager.run(acc, ms.move_node, node.h, destination[0].h)
        await chat.send_message(f"✅ '{node.name}' move ho gaya.")
    elif name in ("rename_folder", "rename_file"):
        new_name = args[1]
        if not valid_name(new_name):
            await chat.send_message("Naya folder naam valid nahi hai.")
            return
        if node.name == new_name:
            await chat.send_message("Folder ka naam pehle se yahi hai.")
            return
        if any(other.h != node.h and other.name.casefold() == new_name.casefold() for other in tree.kids(node.p)):
            await chat.send_message("Us jagah yeh naam pehle se hai. Doosra naam likhein.")
            return
        old = node.name
        ok, failed = await client.rename_many([(node, new_name)])
        if failed or not ok:
            await chat.send_message("Folder rename nahi hua. MEGA folder check karein.")
            return
        if acc.get("save_folder") == node.h:
            await manager.db.mega_accounts.update_one({"id": acc["id"]}, {"$set": {"save_folder_name": new_name}})
        await chat.send_message(f"✅ '{old}' ka naam '{new_name}' ho gaya.")
    elif name in ("delete_folder", "delete_file"):
        if node.h == tree.root:
            await chat.send_message("Cloud Drive delete nahi kar sakte.")
            return
        kb = K([[B("Haan, delete karo", callback_data=f"dx:{acc['id']}:{node.h}"), B("Nahi", callback_data=f"i:{acc['id']}:{node.h}")]])
        await chat.send_message(f"'{node.name}' delete karein? Ye Rubbish Bin mein chala jayega. Button dabayein ya reply mein 'haan' / 'nahi' likhein.", reply_markup=kb)
    elif name in ("share_folder", "share_file"):
        if node.h == tree.root:
            await chat.send_message("Cloud Drive ko is tarah share nahi kar sakte.")
            return
        link = await manager.get_share_link(acc, node.h)
        await chat.send_message("Share link:\n" + link, disable_web_page_preview=True)
    elif name == "select_folder":
        detail = await manager.run(acc, ms.list_folder, node.h)
        await manager.db.mega_accounts.update_one({"id": acc["id"]}, {"$set": {"save_folder": detail["handle"], "save_folder_name": detail["name"]}})
        await chat.send_message(f"Ab links '{detail['name']}' mein save honge ({acc['label']}).")
    elif name == "open_file":
        kb = K([[B("🔗 Share link", callback_data=f"sh:{acc['id']}:{node.h}"), B("✏️ Rename", callback_data=f"r:{acc['id']}:{node.h}")],
                [B("📦 Move", callback_data=f"m:{acc['id']}:{node.h}"), B("🗑 Delete", callback_data=f"d:{acc['id']}:{node.h}")],
                [B("⬅️ Wapas", callback_data=f"o:{acc['id']}:{node.p}")]])
        await chat.send_message(f"File: {node.name}", reply_markup=kb)
    else:
        text, keyboard = await manager.folder_view(acc, node.h)
        await chat.send_message(text, parse_mode="Markdown", reply_markup=keyboard)


def find_files(tree, root, target):
    parts = [part.strip() for part in target.split("/") if part.strip()]
    if len(parts) > 1:
        current = [root]
        for index, part in enumerate(parts):
            want_file = index == len(parts) - 1
            nodes = [node for parent in current for node in tree.kids(parent)
                     if node.is_file == want_file and node.name.casefold() == part.casefold()]
            current = [node.h for node in nodes]
        return [tree.nodes[handle] for handle in current]
    found, stack, seen = [], [root], {root}
    while stack:
        for node in tree.kids(stack.pop()):
            if node.h in seen:
                continue
            seen.add(node.h)
            if node.is_file and node.name.casefold() == target.casefold():
                found.append(node)
            elif not node.is_file:
                stack.append(node.h)
    return found
