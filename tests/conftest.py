from __future__ import annotations

import itertools
import time

import pytest

from app.brain import CustomerDetails, Decision
from app.config import Route, Settings
from app.conversation import Bot
from app.meta import IncomingEvent
from app.pabau import PabauPerson
from app.store import Store

_ids = itertools.count(1)


def customer(text: str, user: str = "18765550100", channel: str = "whatsapp", mid: str | None = None):
    name = "Jane Brown" if channel == "whatsapp" else None  # Instagram webhooks carry no name
    return IncomingEvent(channel, "customer", user, mid or f"in-{next(_ids)}", text, time.time(), name)


def staff(text: str, user: str = "18765550100", channel: str = "whatsapp", mid: str | None = None):
    return IncomingEvent(channel, "staff", user, mid or f"staff-{next(_ids)}", text, time.time())


def decision(reply="Hello! How can I help?", intent="greeting", handoff="none", urgent=False, **customer_fields):
    return Decision(
        reply=reply,
        intent=intent,
        handoff_to=handoff,
        urgent=urgent,
        customer=CustomerDetails(**customer_fields),
        staff_summary="Customer summary.",
    )


class FakeBrain:
    def __init__(self):
        self.queue: list[Decision] = []
        self.calls: list[dict] = []

    def context_note(self, **kwargs) -> str:
        self.last_context = kwargs
        return "context"

    async def decide(self, history, context, channel):
        self.calls.append({"history": history, "context": context, "channel": channel})
        return self.queue.pop(0) if self.queue else decision()


class FakeSender:
    def __init__(self):
        self.sent: list[tuple[str, str, str]] = []
        self.fail = False

    async def send(self, channel, user_id, text):
        if self.fail:
            from app.meta import MetaError

            raise MetaError("boom")
        self.sent.append((channel, user_id, text))
        return [f"out-{next(_ids)}"]

    async def mark_read_and_typing(self, channel, mid):
        pass

    async def instagram_name(self, igsid):
        return "Insta User"


class FakePabau:
    def __init__(self):
        self.people: dict[str, PabauPerson] = {}  # phone digits -> person
        self.leads: list[dict] = []
        self.tasks: list[dict] = []
        self.logs: list[tuple] = []
        self.lookups = 0

    async def find_person_by_phone(self, phone, cc):
        self.lookups += 1
        return self.people.get(phone)

    async def create_lead(self, **kwargs):
        self.leads.append(kwargs)
        return f"L{len(self.leads)}"

    async def log_message(self, kind, record_id, channel, direction, text, sent_at):
        self.logs.append((kind, record_id, channel, direction, text))

    async def task_type_id(self, configured):
        return configured or "T1"

    async def create_task(self, **kwargs):
        self.tasks.append(kwargs)
        return f"A{len(self.tasks)}"


@pytest.fixture
def settings(tmp_path):
    return Settings(
        meta_verify_token="verify",
        meta_app_secret="secret",
        pabau_bot_user_id="U99",
        reply_debounce_seconds=0,
        knowledge_dir=str(tmp_path),
        database_path=":memory:",
        _env_file=None,
    )


@pytest.fixture
def routes():
    return {
        "medspa_coordinator": Route(label="Medspa Coordinator", staff_id="S1"),
        "booking_coordinator": Route(label="Booking Coordinator", staff_id="S2"),
        "clinical_team": Route(label="Clinical Team", team_id="TEAM3"),
        "manager": Route(label="Manager", staff_id="S4"),
    }


@pytest.fixture
async def store():
    s = Store(":memory:")
    await s.open()
    yield s
    await s.close()


@pytest.fixture
def brain():
    return FakeBrain()


@pytest.fixture
def sender():
    return FakeSender()


@pytest.fixture
def pabau():
    return FakePabau()


@pytest.fixture
def bot(store, brain, sender, pabau, settings, routes):
    return Bot(store=store, brain=brain, sender=sender, pabau=pabau, settings=settings, routes=routes)
