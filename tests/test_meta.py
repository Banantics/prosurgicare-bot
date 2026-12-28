import hashlib
import hmac

import httpx
import respx

from app.meta import MetaSender, parse_instagram, parse_whatsapp, split_message, verify_signature


def sign(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_signature_accepts_either_secret_and_rejects_bad():
    body = b'{"x":1}'
    assert verify_signature(body, sign(body, "a"), ["a", ""])
    assert verify_signature(body, sign(body, "b"), ["a", "b"])
    assert not verify_signature(body, sign(body, "c"), ["a", "b"])
    assert not verify_signature(body, None, ["a"])
    assert not verify_signature(body, sign(body, "a"), [""])  # no secret configured -> reject


WA_PAYLOAD = {
    "object": "whatsapp_business_account",
    "entry": [{
        "id": "WABA",
        "changes": [{
            "field": "messages",
            "value": {
                "messaging_product": "whatsapp",
                "metadata": {"display_phone_number": "18765550000", "phone_number_id": "PN"},
                "contacts": [{"profile": {"name": "Jane Brown"}, "wa_id": "18765550100"}],
                "messages": [
                    {"from": "18765550100", "id": "wamid.1", "timestamp": "1766580000",
                     "type": "text", "text": {"body": "Hi there"}},
                    {"from": "18765550100", "id": "wamid.2", "timestamp": "1766580001",
                     "type": "interactive", "interactive": {"type": "button_reply",
                                                            "button_reply": {"id": "b1", "title": "Book"}}},
                    {"from": "18765550100", "id": "wamid.3", "timestamp": "1766580002",
                     "type": "image", "image": {"id": "img", "caption": "my skin"}},
                    {"from": "18765550100", "id": "wamid.4", "timestamp": "1766580003",
                     "type": "reaction", "reaction": {"emoji": "👍"}},
                ],
            },
        }],
    }],
}


def test_parse_whatsapp_messages():
    events = parse_whatsapp(WA_PAYLOAD)
    assert [(e.kind, e.text) for e in events] == [
        ("customer", "Hi there"),
        ("customer", "Book"),
        ("customer", "[Customer sent a image: my skin]"),
    ]
    assert events[0].display_name == "Jane Brown"
    assert events[0].user_id == "18765550100"


def test_parse_whatsapp_business_app_echo_is_staff():
    payload = {"object": "whatsapp_business_account", "entry": [{"changes": [{
        "field": "smb_message_echoes",
        "value": {"message_echoes": [{"from": "18765550000", "to": "18765550100", "id": "wamid.e",
                                       "timestamp": "1766580000", "type": "text",
                                       "text": {"body": "Hi, Maria here"}}]},
    }]}]}
    [event] = parse_whatsapp(payload)
    assert (event.kind, event.user_id, event.text) == ("staff", "18765550100", "Hi, Maria here")


def test_whatsapp_status_updates_are_ignored():
    payload = {"object": "whatsapp_business_account", "entry": [{"changes": [{
        "field": "messages", "value": {"statuses": [{"id": "wamid.x", "status": "read"}]}}]}]}
    assert parse_whatsapp(payload) == []


def test_parse_instagram_customer_and_echo():
    payload = {"object": "instagram", "entry": [{"id": "IGBIZ", "time": 1, "messaging": [
        {"sender": {"id": "U1"}, "recipient": {"id": "IGBIZ"}, "timestamp": 1766580000000,
         "message": {"mid": "m1", "text": "hello"}},
        {"sender": {"id": "IGBIZ"}, "recipient": {"id": "U1"}, "timestamp": 1766580001000,
         "message": {"mid": "m2", "text": "hi from staff", "is_echo": True}},
        {"sender": {"id": "U1"}, "recipient": {"id": "IGBIZ"}, "timestamp": 1766580002000,
         "message": {"mid": "m3", "attachments": [{"type": "image"}]}},
        {"sender": {"id": "U1"}, "recipient": {"id": "IGBIZ"}, "timestamp": 1766580003000,
         "read": {"mid": "m2"}},
    ]}]}
    events = parse_instagram(payload, "IGBIZ")
    assert [(e.kind, e.user_id, e.text) for e in events] == [
        ("customer", "U1", "hello"),
        ("staff", "U1", "hi from staff"),
        ("customer", "U1", "[Customer sent image]"),
    ]
    assert events[0].timestamp == 1766580000


def test_split_message_respects_byte_limit_and_words():
    text = ("Hello there friend. " * 120).strip()
    chunks = split_message(text, 1000)
    assert all(len(c.encode()) <= 1000 for c in chunks)
    assert " ".join(chunks).split() == text.split()
    assert split_message("short", 1000) == ["short"]
    assert split_message("", 1000) == []
    long_word = "é" * 900  # 1800 bytes, no spaces
    assert all(len(c.encode()) <= 1000 for c in split_message(long_word, 1000))
    assert "".join(split_message(long_word, 1000)) == long_word


@respx.mock
async def test_send_whatsapp_and_instagram():
    wa = respx.post("https://graph.facebook.com/v27.0/PN/messages").mock(
        return_value=httpx.Response(200, json={"messages": [{"id": "wamid.out"}]})
    )
    ig = respx.post("https://graph.instagram.com/v27.0/IGBIZ/messages").mock(
        return_value=httpx.Response(200, json={"recipient_id": "U1", "message_id": "mid.out"})
    )
    async with httpx.AsyncClient() as http:
        sender = MetaSender(http, "v27.0", "PN", "WATOKEN", "IGBIZ", "IGTOKEN")
        assert await sender.send("whatsapp", "18765550100", "Hi") == ["wamid.out"]
        assert await sender.send("instagram", "U1", "x " * 700) == ["mid.out", "mid.out"]  # split in two
    body = wa.calls[0].request.content
    assert b'"messaging_product":"whatsapp"' in body and b'"to":"18765550100"' in body
    assert wa.calls[0].request.headers["Authorization"] == "Bearer WATOKEN"
    assert ig.calls[0].request.headers["Authorization"] == "Bearer IGTOKEN"


@respx.mock
async def test_send_error_raises_meta_error():
    from app.meta import MetaError

    respx.post("https://graph.facebook.com/v27.0/PN/messages").mock(
        return_value=httpx.Response(400, json={"error": {"code": 131047, "message": "Re-engagement message"}})
    )
    async with httpx.AsyncClient() as http:
        sender = MetaSender(http, "v27.0", "PN", "T", "IG", "T")
        try:
            await sender.send("whatsapp", "1", "hi")
        except MetaError as e:
            assert "131047" in str(e)
        else:
            raise AssertionError("expected MetaError")
