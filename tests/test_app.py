import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from conftest import FakeBrain, FakeSender


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("META_VERIFY_TOKEN", "verify-me")
    monkeypatch.setenv("META_APP_SECRET", "app-secret")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("PABAU_ENABLED", "false")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "bot.db"))
    monkeypatch.setenv("REPLY_DEBOUNCE_SECONDS", "0")
    from app import config

    config.get_settings.cache_clear()
    monkeypatch.setattr(config.Settings, "model_config", {**config.Settings.model_config, "env_file": None})
    from app.main import app

    with TestClient(app) as c:
        c.app.state.bot.brain = FakeBrain()
        c.app.state.bot.sender = FakeSender()
        yield c
    config.get_settings.cache_clear()


def test_webhook_verification(client):
    ok = client.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "verify-me",
                                        "hub.challenge": "12345"})
    assert ok.status_code == 200 and ok.text == "12345"
    bad = client.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "nope",
                                         "hub.challenge": "12345"})
    assert bad.status_code == 403


def test_unsigned_webhook_rejected(client):
    assert client.post("/webhook", content=b"{}").status_code == 401


def test_signed_whatsapp_message_is_answered(client):
    payload = {"object": "whatsapp_business_account", "entry": [{"changes": [{"field": "messages", "value": {
        "contacts": [{"profile": {"name": "Jane"}, "wa_id": "18765550100"}],
        "messages": [{"from": "18765550100", "id": "wamid.T", "timestamp": "1766580000",
                      "type": "text", "text": {"body": "Hello"}}]}}]}]}
    body = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(b"app-secret", body, hashlib.sha256).hexdigest()
    resp = client.post("/webhook", content=body, headers={"X-Hub-Signature-256": sig})
    assert resp.status_code == 200
    bot = client.app.state.bot
    client.portal.call(bot.drain)
    assert bot.sender.sent == [("whatsapp", "18765550100", "Hello! How can I help?")]


def test_health(client):
    assert client.get("/health").json() == {"ok": True}
