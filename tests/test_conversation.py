import time

from app.pabau import PabauPerson
from conftest import customer, decision, staff


async def say(bot, event):
    await bot.handle_event(event)
    await bot.drain()


async def test_greeting_gets_a_reply_and_no_lead_yet(bot, brain, sender, pabau, store):
    await say(bot, customer("Hi"))
    assert sender.sent == [("whatsapp", "18765550100", "Hello! How can I help?")]
    assert pabau.lookups == 1  # checked once whether they're an existing client
    assert pabau.leads == []  # nothing to record yet
    assert brain.calls[0]["history"] == [{"role": "user", "content": "Hi"}]


async def test_duplicate_webhook_is_answered_once(bot, sender):
    await say(bot, customer("Hi", mid="same"))
    await say(bot, customer("Hi", mid="same"))
    assert len(sender.sent) == 1


async def test_quick_messages_get_one_combined_reply(bot, brain, sender):
    await bot.handle_event(customer("Hi"))
    await bot.handle_event(customer("how much is botox?"))
    await bot.drain()
    assert len(sender.sent) == 1
    assert [m["content"] for m in brain.calls[0]["history"]] == ["Hi", "how much is botox?"]


async def test_enquiry_with_name_creates_lead_then_logs_messages(bot, brain, pabau):
    brain.queue = [
        decision("Lovely to meet you Jane! Which days suit you?", "treatment_enquiry",
                 first_name="Jane", service_interest="Hydrafacial"),
        decision("Great, noted.", "booking", first_name="Jane", service_interest="Hydrafacial",
                 preferred_times="Saturday morning"),
    ]
    await say(bot, customer("I'm Jane, interested in a hydrafacial"))
    assert len(pabau.leads) == 1
    lead = pabau.leads[0]
    assert lead["first_name"] == "Jane" and lead["mobile"] == "18765550100"
    assert "hydrafacial" in lead["description"].lower()
    assert pabau.logs == []  # the transcript went into the new lead itself

    await say(bot, customer("Saturday morning please"))
    assert [(d, t) for _, _, _, d, t in pabau.logs] == [
        ("inbound", "Saturday morning please"),
        ("outbound", "Great, noted."),
    ]


async def test_booking_handoff_creates_task_and_bot_goes_quiet(bot, brain, sender, pabau, store):
    brain.queue = [
        decision("Our Booking Coordinator will confirm your appointment.", "booking",
                 handoff="booking_coordinator", first_name="Jane", service_interest="Laser",
                 preferred_times="Friday 3pm"),
    ]
    await say(bot, customer("Book me for laser Friday 3pm, I'm Jane"))
    assert len(pabau.leads) == 1  # handoff makes sure there's a record
    task = pabau.tasks[0]
    assert task["staff_id"] == "S2"
    assert task["person_kind"] == "lead" and task["person_id"] == "L1"
    assert task["created_by_user_id"] == "U99"
    assert "Friday 3pm" in task["note"] and "Booking Coordinator" in task["note"]
    assert task["due_in_hours"] is None

    conv = await store.find_conversation("whatsapp", "18765550100")
    assert conv.status == "handed_off"

    await say(bot, customer("Also can I bring a friend?"))
    assert len(sender.sent) == 1  # bot stayed quiet
    assert pabau.logs[-1][3:] == ("inbound", "Also can I bring a friend?")


async def test_urgent_medical_concern_goes_to_clinical_team_with_due_date(bot, brain, pabau):
    brain.queue = [decision("Please call 119 now. Our clinical team has been alerted.", "medical_concern",
                            handoff="clinical_team", urgent=True)]
    await say(bot, customer("my face is swelling badly after filler and I can't breathe well"))
    task = pabau.tasks[0]
    assert task["team_id"] == "TEAM3"
    assert task["subject"].startswith("URGENT")
    assert task["due_in_hours"] == 0.5
    assert pabau.leads[0]["first_name"] == "Jane"  # from the WhatsApp profile name


async def test_existing_client_is_recognised_and_task_attached_to_client(bot, brain, pabau):
    pabau.people["18765550100"] = PabauPerson("client", "C7", "Jane", "Brown")
    brain.queue = [decision("I'll pass you to our Manager.", "complaint", handoff="manager")]
    await say(bot, customer("I'm unhappy with my last visit"))
    assert pabau.leads == []
    assert pabau.tasks[0]["person_kind"] == "client" and pabau.tasks[0]["person_id"] == "C7"
    assert brain.last_context["pabau_status"] == "existing client of the clinic"


async def test_staff_reply_from_business_app_pauses_bot(bot, sender, store):
    await say(bot, customer("Hi"))
    await say(bot, staff("Hi Jane, it's Maria from reception"))
    await say(bot, customer("Hi Maria!"))
    assert len(sender.sent) == 1
    conv = await store.find_conversation("whatsapp", "18765550100")
    assert conv.status == "handed_off"


async def test_instagram_echo_of_bot_message_is_not_treated_as_staff(bot, sender, store):
    await say(bot, customer("hey", user="IG1", channel="instagram"))
    bot_text = sender.sent[0][2]
    await say(bot, staff(bot_text, user="IG1", channel="instagram"))  # Meta echoes our own message
    await say(bot, customer("what are your hours?", user="IG1", channel="instagram"))
    assert len(sender.sent) == 2
    conv = await store.find_conversation("instagram", "IG1")
    assert conv.status == "bot"
    assert conv.display_name == "Insta User"


async def test_instagram_phone_given_later_is_looked_up_before_creating_lead(bot, brain, pabau):
    pabau.people["8765550123"] = PabauPerson("lead", "L-old", "Ann", None)
    brain.queue = [decision("Thanks Ann!", "treatment_enquiry", first_name="Ann",
                            phone="8765550123", service_interest="Facial")]
    await say(bot, customer("I'm Ann, 8765550123, want a facial", user="IG2", channel="instagram"))
    assert pabau.leads == []  # matched the existing lead instead of making a duplicate


async def test_send_failure_does_not_crash(bot, sender, store):
    sender.fail = True
    await say(bot, customer("Hi"))
    conv = await store.find_conversation("whatsapp", "18765550100")
    assert conv.last_bot_at is None
    assert await store.unanswered_count(conv.id) == 0


async def test_scheduled_resume_after_quiet_hours(bot, brain, store, sender):
    brain.queue = [decision("Passing you to the team.", "human_requested", handoff="medspa_coordinator")]
    await say(bot, customer("can I speak to a person"))
    conv = await store.find_conversation("whatsapp", "18765550100")
    await store.update_conversation(conv.id, handoff_at=time.time() - 25 * 3600)
    await bot.run_scheduled_checks()
    assert (await store.get_conversation(conv.id)).status == "bot"
    await say(bot, customer("hello again"))
    assert len(sender.sent) == 2


async def test_cold_enquiry_is_flagged_for_follow_up_once(bot, brain, store, pabau):
    brain.queue = [decision("Which day suits you, Jane?", "treatment_enquiry",
                            first_name="Jane", service_interest="Botox")]
    await say(bot, customer("I'm Jane, interested in botox"))
    conv = await store.find_conversation("whatsapp", "18765550100")
    old = time.time() - 30 * 3600
    await store.update_conversation(conv.id, last_customer_at=old, last_bot_at=old + 5)
    await bot.run_scheduled_checks()
    await bot.run_scheduled_checks()
    follow_ups = [t for t in pabau.tasks if t["subject"].startswith("Follow up")]
    assert len(follow_ups) == 1
    assert follow_ups[0]["staff_id"] == "S1"
    assert "template" in follow_ups[0]["note"]


async def test_bare_hello_is_not_flagged(bot, store, pabau):
    await say(bot, customer("hi"))
    conv = await store.find_conversation("whatsapp", "18765550100")
    await store.update_conversation(conv.id, details={}, display_name=None)
    old = time.time() - 30 * 3600
    await store.update_conversation(conv.id, last_customer_at=old, last_bot_at=old + 5)
    await bot.run_scheduled_checks()
    assert pabau.tasks == []


async def test_works_without_pabau(store, brain, sender, settings, routes):
    from app.conversation import Bot

    bot = Bot(store=store, brain=brain, sender=sender, pabau=None, settings=settings, routes=routes)
    brain.queue = [decision("Passing you over.", "complaint", handoff="manager")]
    await say(bot, customer("complaint"))
    assert len(sender.sent) == 1
