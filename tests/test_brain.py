import json
from types import SimpleNamespace

import anthropic
import httpx

from app.brain import DECISION_SCHEMA, Brain, build_system_prompt
from app.conversation import build_history
from app.store import Message

GOOD = {
    "reply": "Hi Jane! Our hydrafacial is lovely.",
    "intent": "treatment_enquiry",
    "handoff_to": "none",
    "urgent": False,
    "customer": {"first_name": "Jane", "last_name": None, "phone": None, "email": None,
                 "service_interest": "Hydrafacial", "preferred_times": None},
    "staff_summary": "Jane asked about hydrafacials.",
}


class FakeMessages:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.kwargs = response, error, None

    async def create(self, **kwargs):
        self.kwargs = kwargs
        if self.error:
            raise self.error
        return self.response


def fake_client(messages):
    return SimpleNamespace(beta=SimpleNamespace(messages=messages))


def response(text, stop_reason="end_turn"):
    return SimpleNamespace(
        stop_reason=stop_reason,
        stop_details=None,
        content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(cache_read_input_tokens=0),
    )


def make_brain(messages, tmp_path):
    (tmp_path / "clinic_info.md").write_text("Hours: 9-5")
    return Brain(fake_client(messages), model="claude-opus-5-5", effort="medium",
                 knowledge_dir=str(tmp_path), timezone="America/Jamaica")


async def test_decide_parses_structured_output_and_sends_expected_request(tmp_path):
    msgs = FakeMessages(response(json.dumps(GOOD)))
    brain = make_brain(msgs, tmp_path)
    d = await brain.decide([{"role": "user", "content": "hydrafacial?"}], "ctx", "whatsapp")
    assert d.reply.startswith("Hi Jane") and d.customer.service_interest == "Hydrafacial"
    kw = msgs.kwargs
    assert kw["model"] == "claude-opus-5-5"
    assert kw["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in kw["betas"]
    assert kw["thinking"] == {"type": "adaptive"}
    assert kw["output_config"]["effort"] == "medium"
    assert kw["output_config"]["format"]["schema"] is DECISION_SCHEMA
    assert kw["messages"][-1] == {"role": "system", "content": "ctx"}
    assert "Hours: 9-5" in kw["system"][0]["text"]


async def test_refusal_and_bad_output_and_api_errors_hand_off_safely(tmp_path):
    for msgs in (
        FakeMessages(response("", stop_reason="refusal")),
        FakeMessages(response("not json")),
        FakeMessages(response(json.dumps({**GOOD, "reply": "  "}))),
        FakeMessages(error=anthropic.APIConnectionError(request=httpx.Request("POST", "https://x"))),
    ):
        d = await make_brain(msgs, tmp_path).decide([{"role": "user", "content": "hi"}], "c", "instagram")
        assert d.handoff_to == "medspa_coordinator"
        assert "team" in d.reply


def test_schema_is_strict():
    assert DECISION_SCHEMA["additionalProperties"] is False
    assert set(DECISION_SCHEMA["required"]) == set(DECISION_SCHEMA["properties"])
    cust = DECISION_SCHEMA["properties"]["customer"]
    assert cust["additionalProperties"] is False and set(cust["required"]) == set(cust["properties"])


def test_system_prompt_includes_all_knowledge_files(tmp_path):
    (tmp_path / "a.md").write_text("AAA")
    (tmp_path / "b.md").write_text("BBB")
    prompt = build_system_prompt(str(tmp_path))
    assert "AAA" in prompt and "BBB" in prompt and "[TO FILL]" in prompt


def test_history_starts_with_customer_and_marks_staff():
    msgs = [
        Message(1, "bot", "old bot msg", None, True, 0),
        Message(2, "customer", "hi", None, True, 0),
        Message(3, "staff", "Maria here", None, True, 0),
        Message(4, "customer", "thanks", None, False, 0),
    ]
    assert build_history(msgs) == [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "[Sent by a member of staff] Maria here"},
        {"role": "user", "content": "thanks"},
    ]
