"""Chat with the assistant in the terminal, without WhatsApp, Instagram or Pabau.

Run:  python -m app.try_chat            (pretends to be WhatsApp)
      python -m app.try_chat instagram
Uses the real Claude model and the files in knowledge/, so it's the quickest way
to check answers before going live. Nothing is sent to customers or to Pabau.
Type 'quit' to stop, 'reset' to start a new conversation.
"""

from __future__ import annotations

import asyncio
import sys
import time

import anthropic

from .brain import Brain
from .config import get_settings, load_routes
from .conversation import Bot
from .meta import IncomingEvent
from .store import Store


class TerminalSender:
    async def send(self, channel: str, user_id: str, text: str) -> list[str]:
        print(f"\n\033[36mAssistant:\033[0m {text}\n")
        return [f"local-{time.time_ns()}"]

    async def mark_read_and_typing(self, channel: str, mid: str) -> None:
        print("\033[2m(typing...)\033[0m")

    async def instagram_name(self, igsid: str) -> str | None:
        return None


async def main() -> None:
    channel = sys.argv[1] if len(sys.argv) > 1 else "whatsapp"
    settings = get_settings().model_copy(update={"reply_debounce_seconds": 0})
    store = Store(":memory:")
    await store.open()
    claude = anthropic.AsyncAnthropic()
    bot = Bot(
        store=store,
        brain=Brain(
            claude,
            model=settings.claude_model,
            effort=settings.claude_effort,
            knowledge_dir=settings.knowledge_dir,
            timezone=settings.clinic_timezone,
        ),
        sender=TerminalSender(),
        pabau=None,
        settings=settings,
        routes=load_routes(settings.staff_routing_file),
    )
    user = "18765550100"
    print(f"Chatting as a {channel} customer. Type 'quit' to stop, 'reset' to start over.\n")
    while True:
        try:
            text = await asyncio.to_thread(input, "\033[33mYou:\033[0m ")
        except EOFError:
            break
        if text.strip().lower() == "quit":
            break
        if text.strip().lower() == "reset":
            user = str(int(user) + 1)
            print("(new conversation)\n")
            continue
        if not text.strip():
            continue
        await bot.handle_event(
            IncomingEvent(channel, "customer", user, f"local-in-{time.time_ns()}", text, time.time(), "Test Customer")
        )
        await bot.drain()
        conv = await store.find_conversation(channel, user)
        if conv and conv.status == "handed_off":
            print(
                f"\033[35m[Handed off to {conv.handoff_department}. In production a Pabau task is "
                f"created and the bot goes quiet. Summary: {conv.summary}]\033[0m\n"
                "(type 'reset' to start a new conversation)\n"
            )
    await claude.close()
    await store.close()


if __name__ == "__main__":
    asyncio.run(main())
