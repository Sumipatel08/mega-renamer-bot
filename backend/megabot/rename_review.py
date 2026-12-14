"""Encrypted rename previews and cautious, explicitly requested undo."""
import asyncio
import html
import io
import json
import time
import uuid
from datetime import datetime, timezone

from motor.motor_asyncio import AsyncIOMotorGridFSBucket
from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as K

from .client import MegaClient, MegaError
from .names import new_name

PAGE_SIZE = 5
PREVIEW_LIFETIME = 1800
UNDO_STATES = ('done', 'partial', 'uncertain', 'running', 'undo_partial', 'undo_uncertain', 'undoing')


class RenameReview:
    def __init__(self, bot):
        self.bot = bot
        self.items = bot.store.db.rename_reviews
        self.bucket = AsyncIOMotorGridFSBucket(bot.store.db, bucket_name='rename_review_blobs')

    async def rows(self, doc):
        output = io.BytesIO()
        await self.bucket.download_to_stream(doc['blob'], output)
        return json.loads(self.bot.store.fernet.decrypt(output.getvalue()))

    @staticmethod
    def page(doc, rows, page=0, undo=False):
        pages = max(1, (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE)
        page = min(max(int(page), 0), pages - 1)
        lines = []
        for row in rows[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]:
            before, after = (row['new'], row['old']) if undo else (row['old'], row['new'])
            lines.append(f"<code>{html.escape(before[:60])}</code> → <code>{html.escape(after[:60])}</code>")
        label = 'Undo preview' if undo else 'Rename preview'
        body = f"🔎 <b>{label}</b> · {len(rows)} items · {page + 1}/{pages}\n\n" + '\n'.join(lines)
        body += '\n\nLong names yahan short hain; complete list download karein. Badle hue items undo mein skip honge.'
        ident = doc['_id']
        action = 'u' if undo else 'c'
        buttons = [[B('✅ Confirm', callback_data=f'rp:{action}:{ident}'), B('❌ Cancel', callback_data=f'rp:x:{ident}')]]
        buttons.append([B('📄 Complete list', callback_data=f'rp:{"e" if undo else "d"}:{ident}')])
        nav = []
        if page:
            nav.append(B('⬅️', callback_data=f'rp:{"q" if undo else "p"}:{ident}:{page - 1}'))
        if page + 1 < pages:
            nav.append(B('➡️', callback_data=f'rp:{"q" if undo else "p"}:{ident}:{page + 1}'))
        if nav:
            buttons.append(nav)
        return body, K(buttons)

    async def preview(self, update, ctx, user, *, get_client=None, expire_session=None, managed_account=None):
        status = await self.bot.send(update, '🔐 MEGA rename preview taiyar ho raha hai…')
        try:
            client = await get_client() if get_client else await self.bot.get_client(update, ctx, user)
            if not client:
                await self.bot.safe_edit(status, '⏳ Too many failed logins. Wait a couple of minutes before trying again.')
                return
            tree = await client.fetch_tree()
            from .bot import keep_old_names
            nodes = self.bot.walk(tree, tree.root, bool(user.get('folders')))
            rows = [{'h': node.h, 'p': node.p, 'old': node.name, 'new': name}
                    for node in nodes if (name := new_name(node.name, user['prefix'], keep_old_names(user), node.is_file))]
            if not rows:
                await self.bot.safe_edit(status, '✅ Sabhi names pehle se match karte hain.')
                return
            source = {'kind': 'manager', 'id': managed_account['id'], 'email': managed_account['email']} if managed_account else {'kind': 'renamer', 'email': (await self.bot.user(update)).get('email')}
            if not source.get('email') or not client.user_handle:
                raise ValueError('Session identity unavailable')
            source['handle'] = client.user_handle
            blob = await self.bucket.upload_from_stream('encrypted', self.bot.store.fernet.encrypt(json.dumps(rows, ensure_ascii=False).encode('utf-8')))
            doc = {'_id': uuid.uuid4().hex, 'user_id': update.effective_user.id, 'source': source,
                   'blob': blob, 'state': 'preview', 'created_at': datetime.now(timezone.utc).isoformat(),
                   'expires_at': time.time() + PREVIEW_LIFETIME, 'prefix': user['prefix'],
                   'mode': 'swap' if keep_old_names(user) else 'replace'}
            try:
                await self.items.insert_one(doc)
            except Exception:
                await self.bucket.delete(blob)
                raise
            text, keyboard = self.page(doc, rows)
            await status.edit_text(text, parse_mode='HTML', reply_markup=keyboard)
        except MegaError as error:
            if error.code == -15:
                if expire_session:
                    await expire_session()
                else:
                    await self.bot.store.logout(update.effective_user.id)
                await self.bot.safe_edit(status, 'Session expired. /login ya /addaccount se reconnect karein.')
            else:
                await self.bot.safe_edit(status, f'❌ {html.escape(str(error))}. Preview nahi bana; koi rename start nahi hua.')
        except Exception as error:
            try:
                await self.bot.store.log('ERROR', f"tg:{update.effective_user.id} rename preview crashed: {type(error).__name__}")
            except Exception:
                pass
            await self.bot.safe_edit(status, '❌ Unexpected error. Please try again.')

    async def last_undo(self, update, ctx):
        doc = await self.items.find_one({'user_id': update.effective_user.id, 'state': {'$in': list(UNDO_STATES)}}, sort=[('action_at', -1)])
        if not doc:
            await self.bot.send(update, 'Undo ke liye koi saved rename nahi hai.')
            return
        try:
            rows = await self.rows(doc)
        except Exception:
            await self.bot.send(update, 'Undo data nahi khula. Original SESSION_SECRET check karein.')
            return
        text, keyboard = self.page(doc, rows, undo=True)
        await self.bot.send(update, text, reply_markup=keyboard)

    async def resolve(self, doc):
        source = doc['source']
        uid = doc['user_id']
        if source['kind'] == 'renamer':
            user = await self.bot.store.get_user(uid) or {}
            data = self.bot.store.decode_session(user)
            if not data or user.get('email') != source['email']:
                raise ValueError('Reconnect the same /login account')
            client = MegaClient(self.bot.http, data['sid'], data['mk'], data['uh'])
        else:
            from .manager import Manager
            manager = self.bot.managers.get(uid)
            if manager is None:
                manager = Manager(self.bot, uid)
                self.bot.managers[uid] = manager
            account = await manager.get_account(source['id'])
            if not account or account.get('email') != source['email']:
                raise ValueError('Managed account unavailable')
            client = await manager.account_client(account)
        if client.user_handle != source['handle']:
            raise ValueError('MEGA account identity changed')
        return client

    async def invalidate_expired(self, doc, client):
        source = doc['source']
        if source['kind'] == 'renamer':
            user = await self.bot.store.get_user(doc['user_id']) or {}
            data = self.bot.store.decode_session(user)
            if data and data.get('sid') == client.sid:
                await self.bot.store.logout(doc['user_id'])
        else:
            manager = self.bot.managers.get(doc['user_id'])
            account = await manager.get_account(source['id']) if manager else None
            if account:
                data = self.bot.store.decode_session(account)
                if not data or data.get('sid') == client.sid:
                    await manager.expire_account(account)

    async def button(self, update, ctx):
        query = update.callback_query
        user = update.effective_user
        if not user or not (self.bot.is_owner(update) or (await self.bot.user(update)).get('authorized')):
            await query.answer('⛔ Not authorized', show_alert=True)
            return
        parts = query.data.split(':')
        action, ident = parts[1:3]
        doc = await self.items.find_one({'_id': ident, 'user_id': user.id})
        if not doc:
            await query.answer('Preview available nahi hai.', show_alert=True)
            return
        if action in ('d', 'e'):
            try:
                rows = await self.rows(doc)
                content = '\n'.join(f"{row['new'] if action == 'e' else row['old']} → {row['old'] if action == 'e' else row['new']}" for row in rows).encode('utf-8')
                if len(content) > 45_000_000:
                    await query.answer('List bahut badi hai; pages dekhein.', show_alert=True)
                    return
            except Exception:
                await query.answer('List unavailable.', show_alert=True)
                return
            await query.answer()
            try:
                await query.message.reply_document(document=io.BytesIO(content), filename='rename-preview.txt')
            except Exception:
                await query.message.reply_text('List send nahi hui. Dobara try karein.')
            return
        if action in ('p', 'q'):
            try:
                rows = await self.rows(doc)
                text, keyboard = self.page(doc, rows, int(parts[3]), undo=action == 'q')
                await query.answer()
                await query.edit_message_text(text, parse_mode='HTML', reply_markup=keyboard)
            except Exception:
                await query.answer('Preview unavailable.', show_alert=True)
            return
        if action == 'x':
            if doc['state'] == 'preview':
                result = await self.items.update_one({'_id': ident, 'user_id': user.id, 'state': 'preview'}, {'$set': {'state': 'cancelled'}})
                text = 'Preview cancel hua. Koi naya change nahi hua.' if result.modified_count else 'Request ki state badal chuki hai; status check karein.'
            else:
                text = 'Preview band hua. Agar operation start hua tha, MEGA par status check karein.'
            await query.answer()
            await query.edit_message_text(text)
            return
        if action not in ('c', 'u'):
            await query.answer('Invalid action.', show_alert=True)
            return
        if (action == 'c' and (doc['state'] != 'preview' or doc['expires_at'] < time.time())) or (action == 'u' and doc['state'] not in UNDO_STATES):
            await query.answer('Preview expire ho gaya ya pehle use ho chuka hai.', show_alert=True)
            return
        lock = self.bot.locks.setdefault(user.id, asyncio.Lock())
        manager = self.bot.managers.get(user.id) if doc['source']['kind'] == 'manager' else None
        if lock.locked() or (manager and manager.lock.locked()) or self.bot.updater.maintenance:
            await query.answer('MEGA operation chal raha hai; baad mein try karein.', show_alert=True)
            return
        async with lock:
            if self.bot.updater.maintenance:
                await query.answer('Update chal raha hai.', show_alert=True)
                return
            email = doc['source']['email'].strip().lower()
            if email in self.bot.busy_accounts:
                await query.answer('Account busy hai.', show_alert=True)
                return
            self.bot.busy_accounts.add(email)
            try:
                await query.answer()
                await self.execute(update, doc, undo=action == 'u')
            finally:
                self.bot.busy_accounts.discard(email)

    async def execute(self, update, doc, *, undo):
        chat = update.effective_chat
        client = None
        try:
            rows = await self.rows(doc)
            client = await self.resolve(doc)
            tree = await client.fetch_tree()
        except MegaError as error:
            if error.code == -15 and client:
                await self.invalidate_expired(doc, client)
            await chat.send_message('Account ya preview access nahi hua. Same MEGA account reconnect karke try karein.')
            return
        except Exception:
            await chat.send_message('Account ya preview access nahi hua. Same MEGA account reconnect karke try karein.')
            return
        candidates = []
        conflicts = 0
        for row in rows:
            node = tree.nodes.get(row['h'])
            if undo:
                if node and node.p == row['p'] and node.name == row['new']:
                    candidates.append((node, row['old']))
                elif not node or node.p != row['p'] or node.name != row['old']:
                    conflicts += 1
            elif not node or node.p != row['p'] or node.name != row['old']:
                await chat.send_message('Files preview ke baad badal gayi hain. Naya /rename preview banayein; koi change nahi hua.')
                return
            else:
                candidates.append((node, row['new']))
        if undo:
            selected = {node.h for node, _ in candidates}
            occupied = {(n.p, n.name) for n in tree.nodes.values() if n.h not in selected}
            safe = []
            for node, name in candidates:
                if (node.p, name) in occupied:
                    conflicts += 1
                else:
                    safe.append((node, name))
            candidates = safe
        if not candidates:
            await chat.send_message(f"Undo ke liye matching items nahi mile. {conflicts} changed ya unavailable items skip hue." if undo else 'Koi items nahi mile.')
            return
        if doc['user_id'] != self.bot.owner_id and not (await self.bot.store.get_user(doc['user_id']) or {}).get('authorized'):
            await chat.send_message('Access revoke ho gaya; koi change nahi hua.')
            return
        started = time.perf_counter()
        old_state = doc['state']
        fields = {'state': 'undoing' if undo else 'running'}
        if not undo:
            fields['action_at'] = datetime.now(timezone.utc).isoformat()
        query = {'_id': doc['_id'], 'user_id': doc['user_id'], 'state': old_state}
        if not undo:
            query['expires_at'] = {'$gt': time.time()}
        claim = await self.items.update_one(query, {'$set': fields})
        if not claim.modified_count:
            await chat.send_message('Request expire ho gayi ya pehle se use ho chuki hai.')
            return
        try:
            try:
                progress_message = await chat.send_message(f"⚡ {'Undo' if undo else 'Rename'}: 0/{len(candidates)} items")
            except Exception:
                progress_message = None

            async def progress(done, total):
                if progress_message:
                    try:
                        await progress_message.edit_text(f"⚡ {'Undo' if undo else 'Rename'}: {done}/{total} items")
                    except Exception:
                        pass

            ok, failed = await client.rename_many(candidates, on_progress=progress)
            state = ('undo_partial' if failed or conflicts else 'undone') if undo else ('partial' if failed else 'done')
            await self.items.update_one({'_id': doc['_id'], 'user_id': doc['user_id']}, {'$set': {'state': state}})
        except asyncio.CancelledError:
            await asyncio.shield(self.items.update_one({'_id': doc['_id'], 'user_id': doc['user_id']}, {'$set': {'state': 'undo_uncertain' if undo else 'uncertain'}}))
            raise
        except Exception as error:
            await self.items.update_one({'_id': doc['_id'], 'user_id': doc['user_id']}, {'$set': {'state': 'undo_uncertain' if undo else 'uncertain'}})
            if isinstance(error, MegaError) and error.code == -15:
                await self.invalidate_expired(doc, client)
            await chat.send_message('Result uncertain hai; MEGA check karein. Automatic retry nahi hoga. /undo se matching items inspect kar sakte hain.')
            return
        if not undo:
            elapsed = max(time.perf_counter() - started, 0.001)
            try:
                await self.bot.store.add_job({
                    'tg_id': doc['user_id'], 'username': update.effective_user.username or update.effective_user.first_name,
                    'mode': doc['mode'], 'args': doc['prefix'], 'folder': '/', 'total': len(candidates),
                    'ok': len(ok), 'failed': failed, 'duration': round(elapsed, 2),
                    'speed': round(len(ok) / elapsed, 1), 'status': 'done' if not failed else ('partial' if ok else 'failed'),
                })
                await self.bot.store.log('INFO' if not failed else 'WARN', f"tg:{doc['user_id']} renamed {len(ok)}/{len(candidates)} items")
            except Exception:
                # The rename journal is authoritative even if dashboard statistics fail.
                pass
        await chat.send_message(f"✅ {'Undo' if undo else 'Rename'}: {len(ok)} complete; {failed} failed; {conflicts} changed/unavailable skip hue." + ('' if undo else ' /undo se restore kar sakte hain.'))
