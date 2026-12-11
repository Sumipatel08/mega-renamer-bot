"""Single-attempt MEGA file upload using encrypted chunks and the existing session."""
import secrets
from urllib.parse import urlsplit

from Crypto.Cipher import AES
from Crypto.Util import Counter
from mega.mega import get_chunks

from .crypto import a32_to_b64, a32_to_bytes, b64url_encode, bytes_to_a32, encrypt_attr, encrypt_key


class UploadError(Exception):
    pass


def upload_url(value):
    if not isinstance(value, str):
        raise UploadError("Invalid upload endpoint")
    url = urlsplit(value)
    host = (url.hostname or "").lower().rstrip(".")
    if (url.scheme not in ("http", "https") or url.username or url.password or url.query or url.fragment
            or not any(host.endswith("." + suffix) for suffix in ("mega.co.nz", "mega.nz", "mega.io"))):
        raise UploadError("Invalid upload endpoint")
    return value.rstrip("/")


async def upload_bytes(client, content, filename, destination):
    """Do not retry any request: a failed commit may already have created a file."""
    response, = await client.request([{"a": "u", "s": len(content)}])
    endpoint = upload_url(response.get("p") if isinstance(response, dict) else None)
    key = [secrets.randbits(32) for _ in range(6)]
    raw_key = a32_to_bytes(key[:4])
    ctr = Counter.new(128, initial_value=((key[4] << 32) + key[5]) << 64)
    cipher = AES.new(raw_key, AES.MODE_CTR, counter=ctr)
    iv = a32_to_bytes([key[4], key[5], key[4], key[5]])
    mac = AES.new(raw_key, AES.MODE_CBC, b"\0" * 16)
    mac_value = b"\0" * 16
    handle = None
    for offset, size in get_chunks(len(content)):
        block = content[offset:offset + size]
        if block:
            padded = block + b"\0" * (-len(block) % 16)
            chunk_mac = AES.new(raw_key, AES.MODE_CBC, iv).encrypt(padded)[-16:]
            mac_value = mac.encrypt(chunk_mac)
        result = await client.http.post(f"{endpoint}/{offset}", content=cipher.encrypt(block), timeout=90, follow_redirects=False)
        if result.status_code != 200:
            raise UploadError("MEGA upload failed")
        handle = result.text.strip()
    if not handle or len(handle) > 1024 or any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for c in handle):
        raise UploadError("MEGA upload result was not confirmed")
    words = bytes_to_a32(mac_value)
    meta = [words[0] ^ words[1], words[2] ^ words[3]]
    file_key = [key[0] ^ key[4], key[1] ^ key[5], key[2] ^ meta[0], key[3] ^ meta[1], key[4], key[5], *meta]
    result, = await client.request([{
        "a": "p", "t": destination, "i": client.req_id,
        "n": [{"h": handle, "t": 0, "a": b64url_encode(encrypt_attr({"n": filename}, key[:4])),
               "k": a32_to_b64(encrypt_key(file_key, client.master_key))}],
    }])
    nodes = result.get("f", []) if isinstance(result, dict) else []
    if not any(isinstance(node, dict) and node.get("h") for node in nodes):
        raise UploadError("MEGA upload confirmation was incomplete")
    return next(node["h"] for node in nodes if isinstance(node, dict) and node.get("h"))
