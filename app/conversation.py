"""The bot's main logic: what happens when a message arrives.

    customer message -> store -> (wait a moment for more) -> look up in Pabau
    -> ask Claude -> send reply -> update Pabau -> hand off to staff if needed

While a chat is handed off the bot stays silent. Any message staff send from the
WhatsApp Business app or the Instagram inbox also marks the chat as handled by
staff. The chat returns to the bot after HANDOFF_QUIET_HOURS without staff activity.
"""

from __future__ import annotations

import asyncio
import collections
import logging
import time
from typing import Protocol

import httpx

from .brain import Brain, Decision
from .config import Route, Settings
from .meta import IncomingEvent, MetaError
from .pabau import PabauClient, PabauError, PabauPerson
from .store import Conversation, Message, Store

log = logging.getLogger(__name__)

CHANNEL_NAMES = {"whatsapp": "WhatsApp", "instagram": "Instagram"}
DETAIL_LABELS = {
    "first_name": "First name",
    "last_name": "Last name",
    "phone": "Phone",
    "email": "Email",
    "service_interest": "Interested in",
    "preferred_times": "Preferred times",
}


class Sender(Protocol):
    async def send(self, channel: str, user_id: str, text: str) -> list[str]: ...
    async def mark_read_and_typing(self, channel: str, mid: str) -> None: ...
    async def instagram_name(self, igsid: str) -> str | None: ...


class Bot:
    def __init__(
        self,
        *,
        store: Store,
        brain: Brain,
        sender: Sender,
        pabau: PabauClient | None,
        settings: Settings,
        routes: dict[str, Route],
    ):
        self.store = store
        self.brain = brain
        self.sender = sender
        self.pabau = pabau
        self.settings = settings
        self.routes = routes
        self._locks: dict[int, asyncio.Lock] = collections.defaultdict(asyncio.Lock)
        self._tasks: set[asyncio.Task] = set()
        # Ids of messages the bot sent recently, so Instagram echoes of them aren't
        # mistaken for staff replies.
        self._sent_ids: collections.deque[str] = collections.deque(maxlen=2000)

    # ------------------------------------------------------------------ intake

    async def handle_event(self, event: IncomingEvent) -> None:
        if event.kind == "staff":
            await self._handle_staff_message(event)
        else:
            await self._handle_customer_message(event)

    async def _handle_customer_message(self, event: IncomingEvent) -> None:
        conv = await self.store.get_or_create_conversation(
            event.channel,
            event.user_id,
            display_name=event.display_name,
            phone=event.user_id if event.channel == "whatsapp" else None,
        )
        handed_off = conv.status == "handed_off"
        is_new = await self.store.add_message(
            conv.id, "customer", event.text, mid=event.mid, answered=handed_off, created_at=event.timestamp or None
        )
        if not is_new:
            return  # Meta delivered this message twice
        await self.store.update_conversation(
            conv.id, last_customer_at=time.time(), follow_up_flagged_at=None
        )
        if handed_off:
            # Staff are handling this chat; just keep Pabau's record complete.
            await self._pabau_log(conv, "inbound", event.text, event.timestamp)
            return
        await self.sender.mark_read_and_typing(event.channel, event.mid)
        self._spawn(self._reply_after_pause(conv.id))

    async def _handle_staff_message(self, event: IncomingEvent) -> None:
        if event.mid in self._sent_ids or await self.store.has_message(event.mid):
            return  # an echo of the bot's own message
        conv = await self.store.find_conversation(event.channel, event.user_id)
        if conv is None:
            conv = await self.store.get_or_create_conversation(event.channel, event.user_id)
        if await self._is_echo_of_recent_bot_message(conv.id, event.text):
            return
        await self.store.add_message(conv.id, "staff", event.text, mid=event.mid)
        now = time.time()
        fields: dict = {"last_staff_at": now}
        if conv.status != "handed_off":
            log.info("Staff replied in %s chat %s; bot goes quiet", event.channel, conv.id)
            fields.update(status="handed_off", handoff_at=now)
        await self.store.update_conversation(conv.id, **fields)
        # Anything the customer sent that the bot hadn't answered yet is now staff's.
        msgs = await self.store.recent_messages(conv.id, 50)
        if msgs:
            await self.store.mark_answered(conv.id, msgs[-1].id)
        await self._pabau_log(conv, "outbound", f"[Staff] {event.text}", event.timestamp)

    async def _is_echo_of_recent_bot_message(self, conversation_id: int, text: str) -> bool:
        # Instagram can deliver the echo before the send call has returned the id.
        for m in await self.store.recent_messages(conversation_id, 5):
            if m.role == "bot" and time.time() - m.created_at < 120 and text.strip() in m.text:
                return True
        return False

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def drain(self) -> None:
        """Wait for in-flight replies (used by tests and on shutdown)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    # ------------------------------------------------------------------- reply

    async def _reply_after_pause(self, conversation_id: int) -> None:
        await asyncio.sleep(self.settings.reply_debounce_seconds)
        try:
            await self.reply(conversation_id)
        except Exception:
            log.exception("Failed to reply in conversation %s", conversation_id)

    async def reply(self, conversation_id: int) -> None:
        async with self._locks[conversation_id]:
            conv = await self.store.get_conversation(conversation_id)
            if conv.status == "handed_off" or await self.store.unanswered_count(conv.id) == 0:
                return

            conv = await self._lookup_in_pabau(conv)
            msgs = await self.store.recent_messages(conv.id, self.settings.history_messages)
            history = build_history(msgs)
            if not history or history[-1]["role"] != "user":
                return
            new_customer_msgs = [m for m in msgs if m.role == "customer" and not m.answered]

            context = self.brain.context_note(
                channel=conv.channel,
                display_name=conv.display_name,
                pabau_status=_pabau_status(conv),
                details=conv.details,
                status="resumed" if any(m.role == "staff" for m in msgs) else "bot",
            )
            decision = await self.brain.decide(history, context, conv.channel)
            details = merge_details(conv.details, decision)

            sent_ok = await self._send(conv, decision.reply)
            now = time.time()
            await self.store.mark_answered(conv.id, msgs[-1].id)
            await self.store.update_conversation(
                conv.id,
                details=details,
                summary=decision.staff_summary,
                **({"last_bot_at": now} if sent_ok else {}),
            )
            conv = await self.store.get_conversation(conv.id)

            # Keep Pabau up to date.
            had_record = bool(conv.pabau_id)
            conv = await self._ensure_lead_if_ready(conv, decision)
            if had_record:  # a newly created lead already holds the transcript
                for m in new_customer_msgs:
                    await self._pabau_log(conv, "inbound", m.text, m.created_at)
                if sent_ok:
                    await self._pabau_log(conv, "outbound", decision.reply, now)

            if decision.handoff_to != "none":
                await self._hand_off(conv, decision)

    async def _send(self, conv: Conversation, text: str) -> bool:
        try:
            ids = await self.sender.send(conv.channel, conv.user_id, text)
        except (MetaError, httpx.HTTPError) as e:
            log.error("Could not send reply to %s %s: %s", conv.channel, conv.user_id, e)
            return False
        self._sent_ids.extend(ids)
        await self.store.add_message(conv.id, "bot", text, mid=ids[0] if ids else None)
        return True

    # ----------------------------------------------------------------- handoff

    async def _hand_off(self, conv: Conversation, decision: Decision) -> None:
        dept = decision.handoff_to
        route = self.routes[dept]
        now = time.time()
        await self.store.update_conversation(
            conv.id, status="handed_off", handoff_department=dept, handoff_at=now
        )
        log.info("Handed %s chat %s to %s (urgent=%s)", conv.channel, conv.id, dept, decision.urgent)
        if not conv.pabau_id:
            conv = await self._create_lead(conv)
        name = _display_name(conv)
        subject = f"{'URGENT ' if decision.urgent else ''}{CHANNEL_NAMES[conv.channel]}: {name}"
        note = "\n\n".join(
            [
                f"Handed to: {route.label}{' (URGENT)' if decision.urgent else ''}",
                f"Summary: {decision.staff_summary}",
                _details_text(conv.details, conv),
                f"Reply to the customer in the {_reply_where(conv.channel)}. The assistant "
                f"stays quiet in this chat until staff have been inactive for "
                f"{self.settings.handoff_quiet_hours:g} hours.",
                "Recent conversation:\n" + await self.store.transcript(conv.id, 30),
            ]
        )
        await self._create_task(conv, subject, note, route, due_in_hours=0.5 if decision.urgent else None)

    async def _create_task(
        self, conv: Conversation, subject: str, note: str, route: Route, due_in_hours: float | None
    ) -> None:
        if not self.pabau:
            log.warning("Pabau not configured; task not created: %s", subject)
            return
        if not self.settings.pabau_bot_user_id:
            log.error("PABAU_BOT_USER_ID is not set, so no Pabau task can be created: %s", subject)
            return
        try:
            task_type = await self.pabau.task_type_id(self.settings.pabau_task_type_id or None)
            await self.pabau.create_task(
                subject=subject,
                note=note,
                created_by_user_id=self.settings.pabau_bot_user_id,
                task_type_id=task_type,
                person_kind=conv.pabau_kind,
                person_id=conv.pabau_id,
                staff_id=route.staff_id,
                team_id=route.team_id,
                due_in_hours=due_in_hours,
            )
        except (PabauError, httpx.HTTPError) as e:
            log.error("Could not create Pabau task %r: %s", subject, e)

    # ------------------------------------------------------------------- Pabau

    async def _lookup_in_pabau(self, conv: Conversation) -> Conversation:
        """Once per chat, check whether this is an existing client or lead."""
        if not self.pabau or conv.pabau_looked_up or conv.pabau_id:
            return conv
        phone = conv.phone or conv.details.get("phone")
        if conv.channel == "instagram" and not conv.display_name:
            if name := await self.sender.instagram_name(conv.user_id):
                await self.store.update_conversation(conv.id, display_name=name)
        if not phone:
            return await self.store.get_conversation(conv.id)  # try again once we have a number
        person: PabauPerson | None = None
        try:
            person = await self.pabau.find_person_by_phone(phone, self.settings.default_country_code)
        except (PabauError, httpx.HTTPError) as e:
            log.error("Pabau lookup failed: %s", e)
            return conv  # retry on the next message
        fields: dict = {"pabau_looked_up": True}
        if person:
            log.info("Chat %s matches Pabau %s %s", conv.id, person.kind, person.id)
            fields.update(pabau_kind=person.kind, pabau_id=person.id)
            details = dict(conv.details)
            details.setdefault("first_name", person.first_name)
            details.setdefault("last_name", person.last_name)
            fields["details"] = details
        await self.store.update_conversation(conv.id, **fields)
        return await self.store.get_conversation(conv.id)

    async def _ensure_lead_if_ready(self, conv: Conversation, decision: Decision) -> Conversation:
        """Create a lead once there's a real enquiry: we know their name and what they want."""
        if not self.pabau or conv.pabau_id:
            return conv
        if conv.channel == "instagram" and conv.details.get("phone") and not conv.pabau_looked_up:
            conv = await self._lookup_in_pabau(conv)
            if conv.pabau_id:
                return conv
        d = conv.details
        enquiry = d.get("service_interest") or decision.intent in ("treatment_enquiry", "booking")
        if d.get("first_name") and enquiry and decision.handoff_to == "none":
            return await self._create_lead(conv)
        return conv  # a handoff creates the lead itself

    async def _create_lead(self, conv: Conversation) -> Conversation:
        if not self.pabau:
            return conv
        d = conv.details
        first, last = d.get("first_name"), d.get("last_name")
        if not first and conv.display_name:
            first, _, rest = conv.display_name.partition(" ")
            last = last or rest or None
        source = (
            self.settings.pabau_whatsapp_source_id
            if conv.channel == "whatsapp"
            else self.settings.pabau_instagram_source_id
        )
        description = "\n\n".join(
            [
                f"Enquiry received on {CHANNEL_NAMES[conv.channel]} via the automated assistant.",
                f"Summary: {conv.summary or '-'}",
                _details_text(d, conv),
                "Conversation:\n" + await self.store.transcript(conv.id),
            ]
        )
        try:
            lead_id = await self.pabau.create_lead(
                first_name=first or f"{CHANNEL_NAMES[conv.channel]} enquiry",
                last_name=last,
                mobile=conv.phone or d.get("phone"),
                email=d.get("email"),
                description=description,
                source_id=source or None,
                custom_tag=f"{CHANNEL_NAMES[conv.channel]} assistant",
            )
        except (PabauError, httpx.HTTPError) as e:
            log.error("Could not create Pabau lead for chat %s: %s", conv.id, e)
            return conv
        log.info("Created Pabau lead %s for chat %s", lead_id, conv.id)
        await self.store.update_conversation(conv.id, pabau_kind="lead", pabau_id=lead_id, pabau_looked_up=True)
        return await self.store.get_conversation(conv.id)

    async def _pabau_log(self, conv: Conversation, direction: str, text: str, ts: float) -> None:
        if not (self.pabau and conv.pabau_id and self.settings.pabau_log_each_message):
            return
        try:
            await self.pabau.log_message(
                conv.pabau_kind or "lead", conv.pabau_id, conv.channel, direction, text, ts or time.time()
            )
        except (PabauError, httpx.HTTPError) as e:
            log.warning("Could not log message to Pabau: %s", e)

    # ------------------------------------------------------- scheduled checks

    async def run_scheduled_checks(self) -> None:
        """Hand quiet chats back to the bot, and flag enquiries that went cold."""
        now = time.time()
        for conv in await self.store.conversations_to_resume(now - self.settings.handoff_quiet_hours * 3600):
            log.info("Chat %s had no staff activity for a while; bot resumes", conv.id)
            await self.store.update_conversation(conv.id, status="bot", handoff_department=None)

        for conv in await self.store.conversations_needing_follow_up(
            now - self.settings.follow_up_after_hours * 3600
        ):
            async with self._locks[conv.id]:
                await self.store.update_conversation(conv.id, follow_up_flagged_at=now)
                d = conv.details
                if not (conv.pabau_id or d.get("service_interest") or d.get("first_name")):
                    continue  # just a "hi" with nothing to follow up on
                if not conv.pabau_id:
                    conv = await self._create_lead(conv)
                hours = (now - (conv.last_customer_at or now)) / 3600
                note = "\n\n".join(
                    [
                        f"This {CHANNEL_NAMES[conv.channel]} enquiry went quiet {hours:.0f} hours ago "
                        "without being booked or handed to staff. Consider following up.",
                        f"Summary: {conv.summary or '-'}",
                        _details_text(d, conv),
                        _window_note(conv.channel),
                        "Recent conversation:\n" + await self.store.transcript(conv.id, 30),
                    ]
                )
                await self._create_task(
                    conv,
                    f"Follow up {CHANNEL_NAMES[conv.channel]}: {_display_name(conv)}",
                    note,
                    self.routes["medspa_coordinator"],
                    due_in_hours=24,
                )


# ---------------------------------------------------------------- helpers


def build_history(msgs: list[Message]) -> list[dict]:
    """Turn stored messages into Claude's user/assistant turns."""
    history: list[dict] = []
    for m in msgs:
        if m.role == "customer":
            history.append({"role": "user", "content": m.text})
        elif m.role == "bot":
            history.append({"role": "assistant", "content": m.text})
        else:
            history.append({"role": "assistant", "content": f"[Sent by a member of staff] {m.text}"})
    while history and history[0]["role"] != "user":
        history.pop(0)  # the conversation must start with the customer
    return history


def merge_details(old: dict, decision: Decision) -> dict:
    merged = dict(old)
    for key, value in decision.customer.model_dump().items():
        if value and str(value).strip():
            merged[key] = str(value).strip()
    return merged


def _pabau_status(conv: Conversation) -> str:
    if conv.pabau_kind == "client":
        return "existing client of the clinic"
    if conv.pabau_kind == "lead":
        return "has an enquiry (lead) on file"
    return "not found; treat as a new enquiry"


def _display_name(conv: Conversation) -> str:
    d = conv.details
    name = " ".join(p for p in (d.get("first_name"), d.get("last_name")) if p)
    return name or conv.display_name or (conv.phone or "customer")


def _details_text(details: dict, conv: Conversation) -> str:
    lines = [f"{label}: {details[key]}" for key, label in DETAIL_LABELS.items() if details.get(key)]
    if conv.channel == "whatsapp" and not details.get("phone"):
        lines.append(f"WhatsApp number: +{conv.user_id}")
    if conv.display_name:
        lines.append(f"{CHANNEL_NAMES[conv.channel]} profile name: {conv.display_name}")
    return "Details collected:\n" + ("\n".join(lines) if lines else "none")


def _reply_where(channel: str) -> str:
    return "WhatsApp Business app" if channel == "whatsapp" else "Instagram inbox (app or Meta Business Suite)"


def _window_note(channel: str) -> str:
    if channel == "whatsapp":
        return (
            "Note: WhatsApp only allows free-form messages within 24 hours of the customer's last "
            "message. After that, start with an approved template message or call them."
        )
    return (
        "Note: Instagram only allows messages within 24 hours of the customer's last message "
        "(7 days for a human agent reply)."
    )
