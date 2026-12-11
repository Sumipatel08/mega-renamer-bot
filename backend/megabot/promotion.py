"""Attach an inbox item to each imported MEGA link without replaying writes."""
from . import manager_service as ms
from .inbox import Inbox
from .upload import upload_bytes


class PromotionError(Exception):
    pass


async def prepare(manager):
    state = await manager.get_state()
    ident = state.get('promotion_item_id')
    if not ident:
        return None
    inbox = Inbox(manager)
    item = await inbox.item(ident)
    if not item:
        raise PromotionError('Selected promo file inbox mein nahi mila. /promo check karein.')
    try:
        content = await inbox.payload(item)
    except Exception as exc:
        raise PromotionError('Promo file access nahi hua. SESSION_SECRET aur /inbox check karein.') from exc
    return {'name': item['name'], 'content': content, 'folder_name': state.get('promotion_folder_name') or 'Promotional'}


async def add_to_import(manager, account, imported_handle, is_folder, promo):
    """Return the number of new nodes inside an imported folder for share validation."""
    client = await manager.account_client(account)
    tree = await client.fetch_tree()
    parent = imported_handle if is_folder else (account.get('save_folder') or tree.root)
    if not parent or (parent != tree.root and (parent not in tree.nodes or tree.nodes[parent].is_file)):
        raise PromotionError('Copied item ya destination folder access nahi hua.')
    matches = [node for node in tree.kids(parent) if not node.is_file and node.name == promo['folder_name']]
    if len(matches) > 1:
        raise PromotionError('Ek se zyada promotional folders hain; destination check karein.')
    if matches:
        folder = matches[0].h
        created = 0
    else:
        folder = await manager.run(account, ms.mkdir, promo['folder_name'], parent)
        if not folder:
            raise PromotionError('Promotional folder creation confirm nahi hua.')
        created = 1
    await upload_bytes(client, promo['content'], promo['name'], folder)
    return created + 1 if is_folder else 0
