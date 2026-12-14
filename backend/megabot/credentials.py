"""Encrypted, user-managed MEGA credentials; never used for automatic login."""
import hashlib
import uuid
from datetime import datetime, timezone

from cryptography.fernet import InvalidToken
from pymongo.errors import DuplicateKeyError


def email_key(email):
    return hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()


class CredentialUnavailable(Exception):
    """An encrypted credential cannot be read with the current key."""


class CredentialConflict(Exception):
    """A different password is already saved for this email."""


class CredentialVault:
    def __init__(self, store, db=None):
        self.collection = (store.db if db is None else db).manager_credentials
        self.fernet = store.fernet

    def encrypt(self, text):
        return self.fernet.encrypt(text.encode("utf-8")).decode("ascii")

    def decrypt(self, token):
        try:
            return self.fernet.decrypt(token.encode("ascii")).decode("utf-8")
        except (InvalidToken, UnicodeError, AttributeError, TypeError, ValueError) as exc:
            raise CredentialUnavailable from exc

    async def save(self, email, password, *, state, overwrite):
        email = email.strip().lower()
        key = email_key(email)
        current = await self.collection.find_one({"email_hash": key})
        if current and not overwrite:
            if self.decrypt(current.get("email_ciphertext")) != email or self.decrypt(current.get("password_ciphertext")) != password:
                raise CredentialConflict
            return False
        now = datetime.now(timezone.utc).isoformat()
        values = {"email_ciphertext": self.encrypt(email), "password_ciphertext": self.encrypt(password),
                  "state": state, "updated_at": now}
        try:
            if overwrite:
                await self.collection.update_one(
                    {"email_hash": key},
                    {"$set": values, "$setOnInsert": {"_id": uuid.uuid4().hex, "created_at": now}},
                    upsert=True,
                )
            else:
                await self.collection.insert_one({"_id": uuid.uuid4().hex, "email_hash": key,
                                                  "created_at": now, **values})
        except DuplicateKeyError:
            # A concurrent insert is not an authorization to overwrite it.
            raise CredentialConflict from None
        return True

    async def list_page(self, page, size=8):
        count = await self.collection.count_documents({})
        pages = max(1, (count + size - 1) // size)
        page = min(max(0, page), pages - 1)
        rows = await self.collection.find({}, {"email_ciphertext": 1, "state": 1}).sort("created_at", -1).skip(page * size).limit(size).to_list(size)
        return rows, page, pages

    async def get(self, credential_id):
        return await self.collection.find_one({"_id": credential_id})

    async def delete(self, credential_id):
        return await self.collection.delete_one({"_id": credential_id})

    async def delete_email(self, email):
        return await self.collection.delete_one({"email_hash": email_key(email)})
