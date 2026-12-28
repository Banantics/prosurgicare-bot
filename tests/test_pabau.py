import json

import httpx
import pytest
import respx

from app.pabau import PabauClient, PabauError, clean_text, phone_variants

BASE = "https://api-partner-us.pabau.com"


def make_client(http):
    return PabauClient(http, region="us", company_id="123", client_id="cid", client_secret="csec")


def token_route():
    return respx.post(f"{BASE}/v1/oauth/token").mock(
        return_value=httpx.Response(200, json={"access_token": "tok", "expires_in": 900,
                                                "scope": "leads.read leads.create", "token_type": "Bearer"})
    )


def test_phone_variants_and_clean_text():
    assert phone_variants("+1 (876) 555-0100", "1") == ["18765550100", "8765550100"]
    assert phone_variants("12", "1") == []
    assert clean_text("a <b> c\x07", one_line=True) == "a (b) c"
    assert clean_text("x" * 60, max_len=55).endswith("…")
    assert len(clean_text("x" * 60, max_len=55)) == 55


@respx.mock
async def test_token_is_reused_and_sent_with_api_version():
    tok = token_route()
    leads = respx.get(f"{BASE}/v1/activity-types").mock(
        return_value=httpx.Response(200, json={"data": [{"id": "5", "name": "Call", "is_active": True},
                                                        {"id": "9", "name": "Task", "is_active": True}]})
    )
    async with httpx.AsyncClient() as http:
        p = make_client(http)
        assert await p.task_type_id(None) == "9"
        assert await p.task_type_id(None) == "9"  # cached, no second call
        await p._request("GET", "/v1/activity-types")
    assert tok.call_count == 1
    form = dict(x.split("=") for x in tok.calls[0].request.content.decode().split("&"))
    assert form["grant_type"] == "client_credentials" and form["audience"] == "clinic%3A123"
    req = leads.calls[0].request
    assert req.headers["Authorization"] == "Bearer tok"
    assert req.headers["Pabau-Api-Version"] == "2026-11-08"


@respx.mock
async def test_find_person_prefers_client_then_lead():
    token_route()
    clients = respx.post(f"{BASE}/v1/clients/search").mock(return_value=httpx.Response(200, json={"data": []}))
    respx.post(f"{BASE}/v1/leads/search").mock(
        return_value=httpx.Response(200, json={"data": [
            {"id": 1, "first_name": "Old", "is_deleted": True},
            {"id": 2, "first_name": "Jane", "last_name": "Brown", "is_deleted": False},
        ]})
    )
    async with httpx.AsyncClient() as http:
        person = await make_client(http).find_person_by_phone("18765550100", "1")
    assert (person.kind, person.id, person.first_name) == ("lead", "2", "Jane")
    body = json.loads(clients.calls[0].request.content)
    values = {f["filters"][0]["value"] for f in body["filterGroups"]}
    assert values == {"18765550100", "8765550100"}
    assert "Idempotency-Key" not in clients.calls[0].request.headers  # searches are reads


@respx.mock
async def test_create_lead_body():
    token_route()
    route = respx.post(f"{BASE}/v1/leads").mock(return_value=httpx.Response(201, json={"data": {"id": "77"}}))
    async with httpx.AsyncClient() as http:
        lead_id = await make_client(http).create_lead(
            first_name="Jane", last_name=None, mobile="+1 876 555 0100", email="j@x.com",
            description="Wants <laser>", source_id="S9", custom_tag="WhatsApp assistant",
        )
    assert lead_id == "77"
    req = route.calls[0].request
    body = json.loads(req.content)
    assert body["first_name"] == "Jane" and body["last_name"] == "(not given)"
    assert body["contact"] == {"mobile": "+18765550100", "email": "j@x.com"}
    assert body["marketing"] == {"source": {"id": "S9"}}
    assert body["notes"]["description"] == "Wants (laser)"
    assert req.headers["Idempotency-Key"]


@respx.mock
async def test_create_task_and_log_message_bodies():
    token_route()
    act = respx.post(f"{BASE}/v1/activities").mock(return_value=httpx.Response(201, json={"data": {"id": "A1"}}))
    com = respx.post(f"{BASE}/v1/communications").mock(return_value=httpx.Response(201, json={"data": {"id": "C1"}}))
    async with httpx.AsyncClient() as http:
        p = make_client(http)
        await p.create_task(subject="URGENT WhatsApp: Jane Brown with a very long name indeed yes",
                            note="note", created_by_user_id="U1", task_type_id="9",
                            person_kind="lead", person_id="77", team_id="T3", due_in_hours=0.5)
        await p.log_message("client", "C7", "whatsapp", "inbound", "hello", 1766580000)
    task = json.loads(act.calls[0].request.content)
    assert len(task["subject"]) <= 55
    assert task["lead"] == {"id": "77"} and task["assigned_team"] == {"id": "T3"}
    assert task["created_by"] == {"id": "U1"} and task["type"] == {"id": "9"} and "due_end_at" in task
    log = json.loads(com.calls[0].request.content)
    assert log["client_id"] == "C7" and log["channel"] == "whatsapp" and log["direction"] == "inbound"
    assert log["sent_at"].endswith("Z")


@respx.mock
async def test_expired_token_is_refreshed_once():
    tok = token_route()
    route = respx.get(f"{BASE}/v1/activity-types").mock(
        side_effect=[httpx.Response(401, json={"code": "invalid_token"}), httpx.Response(200, json={"data": []})]
    )
    async with httpx.AsyncClient() as http:
        await make_client(http)._request("GET", "/v1/activity-types")
    assert tok.call_count == 2 and route.call_count == 2


@respx.mock
async def test_wrong_region_redirect_switches_host():
    token_route()
    respx.get(f"{BASE}/v1/staff").mock(return_value=httpx.Response(307, headers={"Pabau-Region": "uk"}))
    uk = respx.get("https://api-partner-uk.pabau.com/v1/staff").mock(
        return_value=httpx.Response(200, json={"data": []})
    )
    respx.post("https://api-partner-uk.pabau.com/v1/oauth/token").mock(
        return_value=httpx.Response(200, json={"access_token": "tok", "expires_in": 900})
    )
    async with httpx.AsyncClient() as http:
        p = make_client(http)
        await p._request("GET", "/v1/staff")
    assert p.region == "uk" and uk.called


@respx.mock
async def test_bad_credentials_give_a_helpful_error():
    respx.post(f"{BASE}/v1/oauth/token").mock(return_value=httpx.Response(400, json={"error": "invalid_grant"}))
    async with httpx.AsyncClient() as http:
        with pytest.raises(PabauError, match="region"):
            await make_client(http).check_credentials()


def test_unknown_region_rejected():
    with pytest.raises(ValueError):
        PabauClient(None, region="jm", company_id="1", client_id="a", client_secret="b")
