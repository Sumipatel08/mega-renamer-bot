"""Read folder sizes from the current user's MEGA Cloud Drive."""
import html
from collections import defaultdict


class FolderListError(ValueError):
    """The account's folder listing could not be read completely."""


async def list_folders(client):
    response, = await client.request([{"a": "f", "c": 1, "r": 1}])
    if not isinstance(response, dict) or not isinstance(response.get("f"), list):
        raise FolderListError("MEGA folder listing unavailable")
    raw = response["f"]
    roots = [node.get("h") for node in raw if isinstance(node, dict) and node.get("t") == 2 and node.get("h")]
    if len(roots) != 1:
        raise FolderListError("Cloud Drive root unavailable")
    children = defaultdict(list)
    handles = set(roots)
    for node in raw:
        if not isinstance(node, dict):
            raise FolderListError("Incomplete folder listing")
        if node.get("t") in (0, 1):
            handle = node.get("h")
            parent = node.get("p")
            if not isinstance(handle, str) or not handle or handle in handles or not isinstance(parent, str):
                raise FolderListError("Invalid node handle")
            handles.add(handle)
            children[parent].append(node)
    totals = {}
    rows = []
    stack = [(node, "", False) for node in reversed(children[roots[0]])]
    seen = set()
    while stack:
        node, parent_path, ready = stack.pop()
        handle, kind = node["h"], node["t"]
        if ready:
            size = sum(totals[child["h"]] for child in children[handle])
            totals[handle] = size
            if node["p"] == roots[0]:
                rows.append((parent_path, size))
            continue
        if handle in seen:
            raise FolderListError("Invalid folder tree")
        seen.add(handle)
        try:
            decoded = client._decode(node) if node.get("k") and node.get("a") else None
        except (ValueError, TypeError, IndexError, KeyError):
            decoded = None
        if not decoded or not isinstance(decoded.name, str):
            raise FolderListError("Folder or file name could not be decoded")
        if kind == 0:
            size = node.get("s")
            if type(size) is not int or size < 0:
                raise FolderListError("File size unavailable")
            totals[handle] = size
            continue
        path = parent_path + "/" + decoded.name
        stack.append((node, path, True))
        stack.extend((child, path, False) for child in reversed(children[handle]))
    return sorted(rows, key=lambda row: row[0].casefold())


def folder_lines(path, size):
    # Splitting before HTML escaping keeps each line within Telegram's limit,
    # even for long paths or names made entirely of HTML special characters.
    parts = [path[i:i + 400] for i in range(0, len(path), 400)] or [""]
    lines = [f"📁 <b>{html.escape(parts[0])} — {size / 1073741824:.2f} GB</b>"]
    lines.extend(f"↳ <b>{html.escape(part)}</b>" for part in parts[1:])
    return lines


def message_chunks(lines, limit=3500):
    chunk = ""
    for line in lines:
        candidate = chunk + ("\n" if chunk else "") + line
        if chunk and (len(candidate) > limit or len(candidate.encode("utf-16-le")) // 2 > limit):
            yield chunk
            chunk = line
        else:
            chunk = candidate
    if chunk:
        yield chunk
