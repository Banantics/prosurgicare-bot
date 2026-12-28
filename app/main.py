"""The web server Meta sends WhatsApp and Instagram messages to.

Run:  uvicorn app.main:app --host 0.0.0.0 --port 8000
Point both the WhatsApp and the Instagram webhook in the Meta App Dashboard at
https://<your-server>/webhook. Run a single worker process: conversation state
and reply timing are kept per process.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging

import anthropic
import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse

from .brain import Brain
from .config import get_settings, load_routes
from .conversation import Bot
from .meta import MetaSender, parse_instagram, parse_whatsapp, verify_signature
from .pabau import PabauClient
from .store import Store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("prosurgicare")


async def _scheduler(bot: Bot, every_minutes: float) -> None:
    while True:
        await asyncio.sleep(every_minutes * 60)
        try:
            await bot.run_scheduled_checks()
        except Exception:
            log.exception("Scheduled checks failed")


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    if not (settings.meta_verify_token and settings.meta_app_secret):
        raise RuntimeError("Set META_VERIFY_TOKEN and META_APP_SECRET in .env before starting the server")
    http = httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=5.0))
    store = Store(settings.database_path)
    await store.open()

    pabau = None
    if settings.pabau_configured:
        pabau = PabauClient(
            http,
            region=settings.pabau_region,
            company_id=settings.pabau_company_id,
            client_id=settings.pabau_client_id,
            client_secret=settings.pabau_client_secret,
            api_version=settings.pabau_api_version,
        )
    else:
        log.warning("Pabau is not configured: the bot will chat but not record anything in Pabau")

    claude = anthropic.AsyncAnthropic(timeout=60.0)
    bot = Bot(
        store=store,
        brain=Brain(
            claude,
            model=settings.claude_model,
            effort=settings.claude_effort,
            knowledge_dir=settings.knowledge_dir,
            timezone=settings.clinic_timezone,
        ),
        sender=MetaSender(
            http,
            settings.graph_api_version,
            settings.whatsapp_phone_number_id,
            settings.whatsapp_access_token,
            settings.instagram_account_id,
            settings.instagram_access_token,
            settings.instagram_graph_host,
        ),
        pabau=pabau,
        settings=settings,
        routes=load_routes(settings.staff_routing_file),
    )
    app.state.bot = bot
    app.state.settings = settings
    scheduler = asyncio.create_task(_scheduler(bot, settings.follow_up_check_minutes))
    log.info("Prosurgicare assistant started (model %s)", settings.claude_model)
    try:
        yield
    finally:
        scheduler.cancel()
        await bot.drain()
        await claude.close()
        await http.aclose()
        await store.close()


app = FastAPI(title="Prosurgicare WhatsApp & Instagram assistant", lifespan=lifespan)


@app.get("/health")
async def health() -> dict:
    return {"ok": True}


@app.get("/webhook")
async def verify_webhook(request: Request) -> Response:
    """Meta calls this once when you save the webhook URL in the App Dashboard."""
    params = request.query_params
    settings = request.app.state.settings
    if params.get("hub.mode") == "subscribe" and params.get("hub.verify_token") == settings.meta_verify_token:
        return PlainTextResponse(params.get("hub.challenge", ""))
    raise HTTPException(status_code=403, detail="Verification failed")


@app.post("/webhook")
async def receive_webhook(request: Request) -> Response:
    settings = request.app.state.settings
    body = await request.body()
    secrets = [settings.meta_app_secret, settings.instagram_app_secret]
    if not verify_signature(body, request.headers.get("X-Hub-Signature-256"), secrets):
        log.warning("Rejected a webhook with a bad signature")
        raise HTTPException(status_code=401, detail="Bad signature")
    try:
        payload = json.loads(body)
    except ValueError:
        raise HTTPException(status_code=400, detail="Body is not JSON")

    kind = payload.get("object")
    if kind == "whatsapp_business_account":
        events = parse_whatsapp(payload)
    elif kind == "instagram":
        events = parse_instagram(payload, settings.instagram_account_id)
    else:
        events = []

    bot: Bot = request.app.state.bot
    for event in events:
        try:
            await bot.handle_event(event)
        except Exception:
            log.exception("Failed to handle %s message %s", event.channel, event.mid)
    return PlainTextResponse("ok")
