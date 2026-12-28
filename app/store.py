"""SQLite storage for conversations and messages.

One row per customer per channel. Message ids from Meta are stored with a UNIQUE
constraint, so a webhook Meta delivers twice is only handled once.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel TEXT NOT NULL,                 -- 'whatsapp' | 'instagram'
    user_id TEXT NOT NULL,                 -- WhatsApp number or Instagram-scoped id
    display_name TEXT,
    phone TEXT,
    status TEXT NOT NULL DEFAULT 'bot',    -- 'bot' | 'handed_off'
    handoff_department TEXT,
    handoff_at REAL,
    last_staff_at REAL,
    last_customer_at REAL,
    last_bot_at REAL,
    pabau_kind TEXT,                       -- 'lead' | 'client' | NULL
    pabau_id TEXT,
    pabau_looked_up INTEGER NOT NULL DEFAULT 0,
    details_json TEXT NOT NULL DEFAULT '{}',
    summary TEXT,
    follow_up_flagged_at REAL,
    created_at REAL NOT NULL,
    UNIQUE(channel, user_id)
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id),
    role TEXT NOT NULL,                    -- 'customer' | 'bot' | 'staff'
    text TEXT NOT NULL,
    mid TEXT UNIQUE,                       -- Meta message id
    answered INTEGER NOT NULL DEFAULT 1,   -- customer messages start at 0
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, id);
"""


@dataclass
class Conversation:
    id: int
    channel: str
    user_id: str
    display_name: str | None
    phone: str | None
    status: str
    handoff_department: str | None
    handoff_at: float | None
    last_staff_at: float | None
    last_customer_at: float | None
    last_bot_at: float | None
    pabau_kind: str | None
    pabau_id: str | None
    pabau_looked_up: bool
    details: dict[str, Any] = field(default_factory=dict)
    summary: str | None = None
    follow_up_flagged_at: float | None = None
    created_at: float = 0.0


@dataclass
class Message:
    id: int
    role: str
    text: str
    mid: str | None
    answered: bool
    created_at: float


def _row_to_conversation(row: aiosqlite.Row) -> Conversation:
    d = dict(row)
    details = json.loads(d.pop("details_json") or "{}")
    d["pabau_looked_up"] = bool(d["pabau_looked_up"])
    return Conversation(details=details, **d)


class Store:
    def __init__(self, path: str):
        self.path = path
        self._db: aiosqlite.Connection | None = None

    async def open(self) -> None:
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._db = await aiosqlite.connect(self.path)
        self._db.row_factory = aiosqlite.Row
        await self._db.execute("PRAGMA journal_mode=WAL")
        await self._db.executescript(SCHEMA)
        await self._db.commit()

    async def close(self) -> None:
        if self._db:
            await self._db.close()
            self._db = None

    @property
    def db(self) -> aiosqlite.Connection:
        if self._db is None:
            raise RuntimeError("Store is not open")
        return self._db

    # --- conversations ------------------------------------------------------

    async def get_or_create_conversation(
        self, channel: str, user_id: str, display_name: str | None = None, phone: str | None = None
    ) -> Conversation:
        now = time.time()
        await self.db.execute(
            "INSERT OR IGNORE INTO conversations (channel, user_id, display_name, phone, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (channel, user_id, display_name, phone, now),
        )
        if display_name:
            await self.db.execute(
                "UPDATE conversations SET display_name = COALESCE(display_name, ?)"
                " WHERE channel = ? AND user_id = ?",
                (display_name, channel, user_id),
            )
        await self.db.commit()
        conv = await self.find_conversation(channel, user_id)
        assert conv is not None
        return conv

    async def find_conversation(self, channel: str, user_id: str) -> Conversation | None:
        cur = await self.db.execute(
            "SELECT * FROM conversations WHERE channel = ? AND user_id = ?", (channel, user_id)
        )
        row = await cur.fetchone()
        return _row_to_conversation(row) if row else None

    async def get_conversation(self, conversation_id: int) -> Conversation:
        cur = await self.db.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,))
        row = await cur.fetchone()
        if row is None:
            raise KeyError(conversation_id)
        return _row_to_conversation(row)

    async def update_conversation(self, conversation_id: int, **fields: Any) -> None:
        if not fields:
            return
        if "details" in fields:
            fields["details_json"] = json.dumps(fields.pop("details"), sort_keys=True)
        if "pabau_looked_up" in fields:
            fields["pabau_looked_up"] = int(bool(fields["pabau_looked_up"]))
        columns = ", ".join(f"{name} = ?" for name in fields)
        await self.db.execute(
            f"UPDATE conversations SET {columns} WHERE id = ?", (*fields.values(), conversation_id)
        )
        await self.db.commit()

    async def conversations_needing_follow_up(self, older_than: float) -> list[Conversation]:
        """Chats the bot is handling where the customer went quiet after the bot replied."""
        cur = await self.db.execute(
            "SELECT * FROM conversations WHERE status = 'bot' AND follow_up_flagged_at IS NULL"
            " AND last_bot_at IS NOT NULL AND last_customer_at IS NOT NULL"
            " AND last_bot_at >= last_customer_at AND last_customer_at < ?",
            (older_than,),
        )
        return [_row_to_conversation(r) for r in await cur.fetchall()]

    async def conversations_to_resume(self, quiet_since: float) -> list[Conversation]:
        """Handed-off chats with no staff activity since `quiet_since`."""
        cur = await self.db.execute(
            "SELECT * FROM conversations WHERE status = 'handed_off'"
            " AND MAX(COALESCE(handoff_at, 0), COALESCE(last_staff_at, 0)) < ?",
            (quiet_since,),
        )
        return [_row_to_conversation(r) for r in await cur.fetchall()]

    # --- messages -----------------------------------------------------------

    async def add_message(
        self,
        conversation_id: int,
        role: str,
        text: str,
        mid: str | None = None,
        answered: bool = True,
        created_at: float | None = None,
    ) -> bool:
        """Store a message. Returns False if a message with this Meta id was already stored."""
        try:
            await self.db.execute(
                "INSERT INTO messages (conversation_id, role, text, mid, answered, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (conversation_id, role, text, mid, int(answered), created_at or time.time()),
            )
        except aiosqlite.IntegrityError:
            return False
        await self.db.commit()
        return True

    async def has_message(self, mid: str) -> bool:
        cur = await self.db.execute("SELECT 1 FROM messages WHERE mid = ?", (mid,))
        return await cur.fetchone() is not None

    async def recent_messages(self, conversation_id: int, limit: int) -> list[Message]:
        cur = await self.db.execute(
            "SELECT id, role, text, mid, answered, created_at FROM messages"
            " WHERE conversation_id = ? ORDER BY id DESC LIMIT ?",
            (conversation_id, limit),
        )
        rows = await cur.fetchall()
        return [
            Message(r["id"], r["role"], r["text"], r["mid"], bool(r["answered"]), r["created_at"])
            for r in reversed(rows)
        ]

    async def unanswered_count(self, conversation_id: int) -> int:
        cur = await self.db.execute(
            "SELECT COUNT(*) FROM messages WHERE conversation_id = ? AND role = 'customer' AND answered = 0",
            (conversation_id,),
        )
        row = await cur.fetchone()
        return int(row[0]) if row else 0

    async def mark_answered(self, conversation_id: int, up_to_id: int) -> None:
        await self.db.execute(
            "UPDATE messages SET answered = 1 WHERE conversation_id = ? AND id <= ? AND answered = 0",
            (conversation_id, up_to_id),
        )
        await self.db.commit()

    async def transcript(self, conversation_id: int, limit: int = 200) -> str:
        names = {"customer": "Customer", "bot": "Assistant", "staff": "Staff"}
        msgs = await self.recent_messages(conversation_id, limit)
        return "\n".join(f"{names.get(m.role, m.role)}: {m.text}" for m in msgs)
