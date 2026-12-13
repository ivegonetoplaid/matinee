"""A profile's API keys: named credentials its holder makes for a client such as a voice assistant.

Only a device holding the profile lists, makes or revokes its keys, checked by
the store in the same transaction (`Store.writing`, `Store.reading`). A key's
secret is returned once, by `make`, and the store keeps only its digest, so no
later call can show it again. Revoking deletes the key; the next request with
it is refused. Deleting the profile deletes its keys. A key authorizes only the
client API (`matinee.web.client`), as its profile, read-only.
"""

from __future__ import annotations

import secrets
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass

from matinee.store import KEY_PREFIX, Store, StoreError, clean_name, key_digest, now

MAX_KEYS = 10


@dataclass(frozen=True)
class ApiKey:
    """A key as its profile's page lists it: never its secret."""

    id: int
    name: str
    created_at: str
    last_used_at: str | None


def _key(row: sqlite3.Row) -> ApiKey:
    return ApiKey(
        id=int(row["id"]),
        name=str(row["name"]),
        created_at=str(row["created_at"]),
        last_used_at=None if row["last_used_at"] is None else str(row["last_used_at"]),
    )


class Keys:
    """A profile's API keys, read and written through the store's ownership checks."""

    def __init__(self, store: Store) -> None:
        self._store = store

    def listed(self, profile_id: int, by: Sequence[str]) -> list[ApiKey]:
        """The profile's keys, oldest first."""
        with self._store.reading(profile_id, by) as db:
            rows = db.execute("SELECT * FROM api_keys WHERE profile_id = ? ORDER BY id", (profile_id,)).fetchall()
        return [_key(r) for r in rows]

    def make(self, profile_id: int, name: str, by: Sequence[str]) -> tuple[ApiKey, str]:
        """A new named key for the profile and its secret, which nothing returns again; refuses a bad name and an
        eleventh key."""
        display = clean_name(name)
        secret = KEY_PREFIX + secrets.token_urlsafe(32)
        with self._store.writing(profile_id, by) as db:
            if (
                db.execute("SELECT COUNT(*) FROM api_keys WHERE profile_id = ?", (profile_id,)).fetchone()[0]
                >= MAX_KEYS
            ):
                raise StoreError("too_many_keys", f"a profile holds at most {MAX_KEYS} API keys")
            cur = db.execute(
                "INSERT INTO api_keys (profile_id, name, key_hash, created_at) VALUES (?, ?, ?, ?)",
                (profile_id, display, key_digest(secret), now()),
            )
            row = db.execute("SELECT * FROM api_keys WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _key(row), secret

    def revoke(self, profile_id: int, key_id: int, by: Sequence[str]) -> bool:
        """Delete one of the profile's keys; False when the profile has no key with that id."""
        with self._store.writing(profile_id, by) as db:
            gone = db.execute("DELETE FROM api_keys WHERE id = ? AND profile_id = ?", (key_id, profile_id)).rowcount
        return gone > 0
