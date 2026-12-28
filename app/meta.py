"""WhatsApp Cloud API and Instagram Messaging API: webhook parsing and sending."""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
from dataclasses import dataclass
from typing import Any, Iterable

import httpx

log = logging.getLogger(__name__)

WHATSAPP_MAX_CHARS = 4096
INSTAGRAM_MAX_BYTES = 1000


@dataclass
class IncomingEvent:
    """One message from a webhook, already normalised across WhatsApp and Instagram.

    kind is 'customer' for a message the customer sent, or 'staff' for a message
    someone at the clinic sent from the WhatsApp Business app / Instagram inbox.
    """

    channel: str  # 'whatsapp' | 'instagram'
    kind: str  # 'customer' | 'staff'
    user_id: str  # the customer's WhatsApp number or Instagram-scoped id
    mid: str
    text: str
    timestamp: float
    display_name: str | None = None


def verify_signature(body: bytes, header: str | None, secrets: Iterable[str]) -> bool:
    """Check Meta's X-Hub-Signature-256 header against each configured app secret."""
    if not header or not header.startswith("sha256="):
        return False
    received = header.removeprefix("sha256=")
    for secret in secrets:
        if not secret:
            continue
        expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        if hmac.compare_digest(expected, received):
            return True
    return False


# --- parsing ----------------------------------------------------------------


def _whatsapp_text(msg: dict[str, Any]) -> str:
    kind = msg.get("type")
    if kind == "text":
        return (msg.get("text") or {}).get("body", "")
    if kind == "button":
        return (msg.get("button") or {}).get("text", "")
    if kind == "interactive":
        inter = msg.get("interactive") or {}
        reply = inter.get("button_reply") or inter.get("list_reply") or {}
        return reply.get("title", "")
    if kind in ("image", "video", "document", "audio", "sticker"):
        caption = (msg.get(kind) or {}).get("caption")
        label = {"audio": "a voice note or audio file"}.get(kind, f"a {kind}")
        return f"[Customer sent {label}{': ' + caption if caption else ''}]"
    if kind == "location":
        return "[Customer shared a location]"
    if kind == "reaction":
        return ""  # emoji reactions don't need a reply
    return f"[Customer sent a {kind or 'message'} the assistant cannot read]"


def parse_whatsapp(payload: dict[str, Any]) -> list[IncomingEvent]:
    events: list[IncomingEvent] = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value") or {}
            field = change.get("field")
            if field == "messages":
                names = {
                    c.get("wa_id"): (c.get("profile") or {}).get("name")
                    for c in value.get("contacts", [])
                }
                for msg in value.get("messages", []):
                    text = _whatsapp_text(msg).strip()
                    if not text:
                        continue
                    events.append(
                        IncomingEvent(
                            channel="whatsapp",
                            kind="customer",
                            user_id=msg["from"],
                            mid=msg["id"],
                            text=text,
                            timestamp=float(msg.get("timestamp", 0)),
                            display_name=names.get(msg["from"]),
                        )
                    )
            elif field == "smb_message_echoes":
                # Sent by staff from the WhatsApp Business app (coexistence).
                for msg in value.get("message_echoes", []):
                    events.append(
                        IncomingEvent(
                            channel="whatsapp",
                            kind="staff",
                            user_id=msg.get("to", ""),
                            mid=msg.get("id", ""),
                            text=_whatsapp_text(msg).strip() or "[staff message]",
                            timestamp=float(msg.get("timestamp", 0)),
                        )
                    )
            # 'statuses' (delivered/read receipts) and other fields are ignored.
    return [e for e in events if e.user_id and e.mid]


def parse_instagram(payload: dict[str, Any], business_account_id: str) -> list[IncomingEvent]:
    events: list[IncomingEvent] = []
    for entry in payload.get("entry", []):
        account_id = str(entry.get("id") or business_account_id)
        for item in entry.get("messaging", []):
            sender = str((item.get("sender") or {}).get("id", ""))
            recipient = str((item.get("recipient") or {}).get("id", ""))
            ts = float(item.get("timestamp", 0)) / 1000  # Instagram sends milliseconds
            message = item.get("message")
            postback = item.get("postback")
            if message:
                if message.get("is_deleted") or message.get("is_unsupported"):
                    continue
                text = (message.get("text") or "").strip()
                if not text and message.get("attachments"):
                    kinds = {a.get("type", "file") for a in message["attachments"]}
                    text = f"[Customer sent {', '.join(sorted(kinds))}]"
                if not text:
                    continue
                if message.get("is_echo") or sender == account_id:
                    # Sent from the clinic's account: by this bot or by staff.
                    events.append(
                        IncomingEvent("instagram", "staff", recipient, message.get("mid", ""), text, ts)
                    )
                else:
                    events.append(
                        IncomingEvent("instagram", "customer", sender, message.get("mid", ""), text, ts)
                    )
            elif postback and sender != account_id:
                text = postback.get("title") or postback.get("payload") or ""
                if text:
                    events.append(
                        IncomingEvent("instagram", "customer", sender, postback.get("mid", ""), text, ts)
                    )
    return [e for e in events if e.user_id and e.mid]


# --- sending ----------------------------------------------------------------


def split_message(text: str, max_bytes: int) -> list[str]:
    """Split text into chunks of at most max_bytes (UTF-8), breaking at whitespace."""

    def size(s: str) -> int:
        return len(s.encode())

    text = text.strip()
    if size(text) <= max_bytes:
        return [text] if text else []
    chunks: list[str] = []
    current = ""
    for token in re.split(r"(\s+)", text):  # words and the whitespace between them
        if size(current + token) <= max_bytes:
            current += token
            continue
        if current.strip():
            chunks.append(current.strip())
        current = "" if token.isspace() else token
        # A single word longer than the limit (e.g. a long link) is cut hard.
        while size(current) > max_bytes:
            cut = max_bytes
            while size(current[:cut]) > max_bytes:
                cut -= 1
            chunks.append(current[:cut])
            current = current[cut:]
    if current.strip():
        chunks.append(current.strip())
    return chunks


class MetaSender:
    """Sends replies. Returns the Meta message ids of what was sent."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        graph_api_version: str,
        whatsapp_phone_number_id: str,
        whatsapp_access_token: str,
        instagram_account_id: str,
        instagram_access_token: str,
        instagram_graph_host: str = "graph.instagram.com",
    ):
        self.http = http
        self.version = graph_api_version
        self.wa_phone_id = whatsapp_phone_number_id
        self.wa_token = whatsapp_access_token
        self.ig_id = instagram_account_id
        self.ig_token = instagram_access_token
        self.ig_host = instagram_graph_host

    async def send(self, channel: str, user_id: str, text: str) -> list[str]:
        if channel == "whatsapp":
            return await self._send_whatsapp(user_id, text)
        if channel == "instagram":
            return await self._send_instagram(user_id, text)
        raise ValueError(f"unknown channel {channel}")

    async def _send_whatsapp(self, to: str, text: str) -> list[str]:
        url = f"https://graph.facebook.com/{self.version}/{self.wa_phone_id}/messages"
        ids: list[str] = []
        for chunk in split_message(text, WHATSAPP_MAX_CHARS):
            resp = await self.http.post(
                url,
                headers={"Authorization": f"Bearer {self.wa_token}"},
                json={
                    "messaging_product": "whatsapp",
                    "recipient_type": "individual",
                    "to": to,
                    "type": "text",
                    "text": {"body": chunk, "preview_url": False},
                },
            )
            _raise_for_meta(resp, "WhatsApp send")
            ids += [m["id"] for m in resp.json().get("messages", []) if "id" in m]
        return ids

    async def _send_instagram(self, to: str, text: str) -> list[str]:
        url = f"https://{self.ig_host}/{self.version}/{self.ig_id or 'me'}/messages"
        ids: list[str] = []
        for chunk in split_message(text, INSTAGRAM_MAX_BYTES):
            resp = await self.http.post(
                url,
                headers={"Authorization": f"Bearer {self.ig_token}"},
                json={"recipient": {"id": to}, "message": {"text": chunk}},
            )
            _raise_for_meta(resp, "Instagram send")
            if mid := resp.json().get("message_id"):
                ids.append(mid)
        return ids

    async def mark_read_and_typing(self, channel: str, mid: str) -> None:
        """Show blue ticks and a typing indicator on WhatsApp while Claude thinks. Best effort."""
        if channel != "whatsapp":
            return
        try:
            await self.http.post(
                f"https://graph.facebook.com/{self.version}/{self.wa_phone_id}/messages",
                headers={"Authorization": f"Bearer {self.wa_token}"},
                json={
                    "messaging_product": "whatsapp",
                    "status": "read",
                    "message_id": mid,
                    "typing_indicator": {"type": "text"},
                },
            )
        except httpx.HTTPError:
            pass

    async def instagram_name(self, igsid: str) -> str | None:
        """Look up an Instagram user's name. Best effort; returns None on any failure."""
        try:
            resp = await self.http.get(
                f"https://{self.ig_host}/{self.version}/{igsid}",
                params={"fields": "name,username"},
                headers={"Authorization": f"Bearer {self.ig_token}"},
            )
            if resp.status_code == 200:
                data = resp.json()
                return data.get("name") or data.get("username")
        except httpx.HTTPError:
            pass
        return None


class MetaError(RuntimeError):
    pass


def _raise_for_meta(resp: httpx.Response, what: str) -> None:
    if resp.status_code >= 400:
        try:
            err = resp.json().get("error", {})
            detail = f"{err.get('code')} {err.get('message')}"
        except ValueError:
            detail = resp.text[:300]
        raise MetaError(f"{what} failed ({resp.status_code}): {detail}")
