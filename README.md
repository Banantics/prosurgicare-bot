# Prosurgicare Spa: WhatsApp & Instagram Assistant

An automated assistant that answers Prosurgicare Spa's **WhatsApp** and
**Instagram** messages. It is the clinic's first point of contact: it handles
routine questions itself and passes conversations to the right member of
staff when a person is needed. It works with **Pabau**, the clinic's patient
management system, so every enquiry is recorded and nobody is overlooked.

The assistant does not replace staff. It answers quickly, collects the basics,
and hands over a summary so customers never have to repeat themselves.

---

## Contents

1. [What the assistant does](#1-what-the-assistant-does)
2. [What it looks like for customers](#2-what-it-looks-like-for-customers)
3. [What it means for staff](#3-what-it-means-for-staff)
4. [What it records in Pabau](#4-what-it-records-in-pabau)
5. [What it will not do](#5-what-it-will-not-do)
6. [Setting it up](#6-setting-it-up)
7. [Testing before going live](#7-testing-before-going-live)
8. [Running it](#8-running-it)
9. [Day-to-day changes](#9-day-to-day-changes)
10. [Troubleshooting](#10-troubleshooting)
11. [Project files](#11-project-files)
12. [Good to know](#12-good-to-know)

---

## 1. What the assistant does

When someone messages the clinic on WhatsApp or Instagram, the assistant:

- **Welcomes them** and replies within seconds, at any time of day.
- **Answers common questions** about services, prices, opening hours and
  location, using only the information the clinic has written down.
- **Finds out what they need** with simple, friendly questions.
- **Collects their details**: name, the service they're interested in, and
  preferred appointment times (on Instagram it also asks for a phone number).
- **Passes them to the right person** when needed:

| The customer… | Goes to |
|---|---|
| has a general question | The assistant answers it |
| asks about a treatment or wants a consultation | **Medspa Coordinator** |
| wants to book, change or cancel an appointment | **Booking Coordinator** |
| has a medical concern | **Clinical Team** (serious cases are marked **URGENT**) |
| has a complaint or a complex request | **Manager** |
| asks to speak to a person | Straight to staff, no questions asked |

- **Writes a summary for staff** so they can pick up the conversation
  immediately.
- **Flags enquiries that go quiet** so someone can follow up.

In an emergency (for example difficulty breathing or a severe reaction after a
treatment), the assistant tells the customer to **call 119 or go to the nearest
emergency room** and alerts the Clinical Team.

---

## 2. What it looks like for customers

A typical WhatsApp conversation:

> **Customer:** Hi, how much is a hydrafacial?
>
> **Assistant:** Hi there! Thanks for reaching out to Prosurgicare Spa. Our
> Hydrafacial is [price from the clinic information]. Would you like to book
> one? If so, may I have your name?
>
> **Customer:** Yes! I'm Jane. Saturday morning would be best.
>
> **Assistant:** Lovely, Jane! I've noted Saturday morning for a Hydrafacial.
> Our Booking Coordinator will be in touch to confirm your appointment, and
> you won't need to repeat any of this.

The assistant writes in a warm, professional tone and follows the clinic's
WhatsApp Conversation Training Manual.

---

## 3. What it means for staff

**Staff keep using the apps they already use.** Replies to customers are
written in the **WhatsApp Business app** and the **Instagram inbox** (the
Instagram app or Meta Business Suite), exactly as today.

### When a conversation is handed to you

1. A **task appears in Pabau**, assigned to you or your team. It contains:
   - who the customer is and what they want
   - the details collected (name, service, preferred times, phone)
   - a short summary and the recent conversation
   - **URGENT** in the title if it's a serious medical concern
2. Open the chat in the WhatsApp Business app or the Instagram inbox and reply.
3. The assistant **stays silent** in that chat while you handle it.

### If you reply to a customer first

If a member of staff writes in a chat, the assistant notices and steps back
automatically. There's no need to switch it off.

### When does the assistant take over again?

After **24 hours with no staff messages** in that chat (this can be changed).
It doesn't send anything when this happens. It simply answers the customer's
next message.

### Follow-up tasks

If a customer showed interest but stopped replying for 24 hours, a
**"Follow up"** task is created in Pabau for the Medspa Coordinator.

> **Note:** WhatsApp and Instagram only allow normal messages within 24 hours of
> the customer's last message. For older chats, use an approved WhatsApp
> template message or give the customer a call.

---

## 4. What it records in Pabau

| When | What happens in Pabau |
|---|---|
| A customer messages on WhatsApp | Their number is checked to see if they're an **existing client or lead** |
| There's a real enquiry (a name and what they want) | A **new lead** is created with the source, details and conversation |
| Each message after that | Saved to the customer's **communications** (channel WhatsApp or Instagram) |
| The conversation is handed to staff | A **task** is created for the right person or team |
| An enquiry goes quiet | A **follow-up task** is created |

Existing clients are recognised, so they aren't added again as new leads.

---

## 5. What it will not do

- **Book, change or cancel appointments.** It collects the details and a
  coordinator confirms. It never tells a customer a booking is confirmed.
- **Give medical advice** or say whether a treatment is suitable. That is
  for a consultation.
- **Make up prices, offers or policies.** If something isn't written in the
  clinic information, it says the team will confirm it.
- **Take payments** or see the diary.
- **Look at photos or voice notes.** It tells the customer kindly and offers to
  pass them to the team.

---

## 6. Setting it up

You'll need:
- A computer or server to run it on (with Python 3.10 or newer)
- An **Anthropic (Claude)** account for the AI
- Admin access to the clinic's **Pabau** account
- Access to the clinic's **Meta** (Facebook) Business account, WhatsApp number
  and Instagram account

### Step 1: Open the project in VS Code

1. In VS Code choose **File → Open Folder** and open the **`prosurgicare-bot`**
   folder itself (not the folder above it).
2. Install the recommended Python extensions when VS Code asks.
3. VS Code automatically uses the project's own Python environment (`.venv`).

The environment is already set up on this computer. To set it up on another
computer, open a terminal in the project folder and run:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
```

(On Windows use `.venv\Scripts\pip` instead of `.venv/bin/pip`.)

### Step 2: Add the clinic's information

The assistant only knows what is written in the `knowledge` folder.

- **`knowledge/clinic_info.md`**: address, opening hours, services and
  **prices**, consultation details, policies and FAQs. Replace every
  `[TO FILL]`. Anything still marked `[TO FILL]` is treated as unknown.
- **`knowledge/conversation_manual.md`**: paste the clinic's **WhatsApp
  Conversation Training Manual** here. The assistant follows its tone and wording.

### Step 3: Create the settings file

Make a copy of `.env.example` named `.env`:

```bash
cp .env.example .env
```

Fill it in as you go through the next steps. **Keep this file private**: it
contains passwords and keys.

### Step 4: Connect Claude (the AI)

1. Sign up or log in at <https://platform.claude.com>.
2. Go to **Settings → API keys** and create a key.
3. Paste it into `.env` as `ANTHROPIC_API_KEY`.

### Step 5: Connect Pabau

1. In Pabau, create an **API key** (guide:
   <https://developer.pabau.com/docs/v1/pilot/>). Copy the **client id** and
   **client secret**. The secret is only shown once.
2. Give the key these permissions:
   - `clients.read`, `clients.contact.read`, `clients.create`, `clients.notes.read`
   - `leads.read`, `leads.create`, `leads.contact.read`, `leads.notes.read`, `leads.marketing.read`
   - `communications.read`, `communications.create`
   - `activities.read`, `activities.create`, `activities.subject.read`, `activities.note.read`, `activities.types.read`
   - Optional, so the setup check can list names and ids: `staff.read`, `teams.read`,
     `catalogue.read`, `catalogue.marketing-sources.read`
3. In `.env`, fill in `PABAU_COMPANY_ID`, `PABAU_CLIENT_ID` and `PABAU_CLIENT_SECRET`.
4. In VS Code, open **Run and Debug** and run **Check Pabau connection**
   (or run `.venv/bin/python -m app.check_pabau` in the terminal). It will:
   - find the clinic's Pabau **region** and tell you if `PABAU_REGION` needs changing
   - list any **missing permissions**
   - list **staff**, **teams** and **marketing sources** with their ids
5. In Pabau, create a staff user for the assistant (for example *"WhatsApp
   Assistant"*). Put its **user id** in `.env` as `PABAU_BOT_USER_ID`. Tasks
   are created under this name.
6. Open **`staff_routing.yaml`** and enter who receives each type of handoff,
   using the staff id or team id from the check:

   ```yaml
   booking_coordinator:
     label: Booking Coordinator
     staff_id: 1234        # one person…
     team_id:              # …or a whole team
   ```

7. Optional: set `PABAU_WHATSAPP_SOURCE_ID` and `PABAU_INSTAGRAM_SOURCE_ID`
   so leads show where they came from.

### Step 6: Connect WhatsApp and Instagram

This is done in the Meta developer site (<https://developers.facebook.com>).
You may want help from whoever manages the clinic's Meta Business account.

1. Create a **Meta app** owned by the clinic's Business portfolio and add the
   **WhatsApp** and **Instagram** products.
2. **WhatsApp:**
   - Connect the clinic's WhatsApp number to the **WhatsApp Cloud API**. So staff
     can keep replying from the **WhatsApp Business app**, connect the number in
     **coexistence** mode (offered when onboarding a WhatsApp Business app number).
   - Put the **Phone number ID** in `WHATSAPP_PHONE_NUMBER_ID`.
   - Create a permanent **System User access token** with
     `whatsapp_business_messaging` and put it in `WHATSAPP_ACCESS_TOKEN`.
3. **Instagram:**
   - Connect the clinic's Instagram professional account.
   - Put its account id in `INSTAGRAM_ACCOUNT_ID` and an access token with
     `instagram_business_manage_messages` in `INSTAGRAM_ACCESS_TOKEN`.
   - In Instagram: **Settings → Messages → allow access to messages** for
     connected tools.
4. **Secrets:**
   - `META_APP_SECRET`: from **App settings → Basic → App secret**.
   - `META_VERIFY_TOKEN`: make up any long random password.
   - `INSTAGRAM_APP_SECRET`: only if you use "Instagram API with Instagram Login".
5. **Webhooks** (how Meta delivers messages to the assistant). For both
   WhatsApp and Instagram, set:
   - Callback URL: `https://<your-server-address>/webhook`
   - Verify token: the same value as `META_VERIFY_TOKEN`
   - Subscribe to **messages** (both), plus **smb_message_echoes** for WhatsApp,
     which lets the assistant see when staff reply from the app.
6. Switch the Meta app to **Live** mode.

---

## 7. Testing before going live

### Chat with the assistant in the terminal

Try the real assistant with your clinic information, **without** sending
anything to customers or Pabau:

- VS Code: **Run and Debug → Chat with the bot in the terminal**
- or in the terminal: `.venv/bin/python -m app.try_chat`
  (add `instagram` at the end to pretend to be an Instagram customer)

Type messages as if you were a customer. Type `reset` to start a new
conversation and `quit` to stop. When it hands off, you'll see which team it
chose and the staff summary.

Good things to try:
- "What are your opening hours?"
- "How much is [a service]?"
- "I want to book for Saturday"
- "I had a treatment yesterday and my skin is very swollen"
- "I'm not happy with my last visit"
- "Can I talk to a real person?"

### Automated checks

The project includes automated tests that check the assistant's logic using
pretend versions of WhatsApp, Instagram, Pabau and Claude. Run them from the
**Testing** panel in VS Code, or:

```bash
.venv/bin/python -m pytest
```

---

## 8. Running it

Start the assistant:

- VS Code: **Run and Debug → Run bot**
- or in the terminal:

  ```bash
  .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
  ```

For Meta to reach it, the assistant must be available on the internet at an
**https://** address, for example on a small cloud server. For a quick test
from your own computer you can use a tunnel service such as Cloudflare Tunnel
or ngrok.

- Run **only one copy** of the assistant at a time.
- Conversations are stored in `data/bot.db`. **Back up this file** regularly.
- `https://<your-server-address>/health` shows `{"ok": true}` when it's running.

---

## 9. Day-to-day changes

| To change… | Edit | Then |
|---|---|---|
| Prices, services, hours, FAQs | `knowledge/clinic_info.md` | Restart the assistant |
| Tone and standard wording | `knowledge/conversation_manual.md` | Restart the assistant |
| Who receives each type of handoff | `staff_routing.yaml` | Restart the assistant |
| How long it stays quiet after staff reply | `HANDOFF_QUIET_HOURS` in `.env` | Restart |
| When enquiries are flagged for follow-up | `FOLLOW_UP_AFTER_HOURS` in `.env` | Restart |
| How carefully it thinks (speed vs care) | `CLAUDE_EFFORT` in `.env`: `low`, `medium` or `high` | Restart |
| Turn off message logging to Pabau | `PABAU_LOG_EACH_MESSAGE=false` in `.env` | Restart |

---

## 10. Troubleshooting

| Problem | What to check |
|---|---|
| Customers get no reply | Is the assistant running? Do `/health` and the Meta webhook show it's reachable? Is the Meta app **Live**? |
| Meta says the webhook couldn't be verified | `META_VERIFY_TOKEN` in `.env` must match the token typed into Meta exactly |
| Logs say "Rejected a webhook with a bad signature" | `META_APP_SECRET` is wrong. For Instagram Login apps, also set `INSTAGRAM_APP_SECRET` |
| Replies fail to send | The WhatsApp or Instagram access token may have expired or lack permissions |
| Nothing appears in Pabau | Run **Check Pabau connection**. Check the region, permissions and `PABAU_BOT_USER_ID` |
| Tasks appear but aren't assigned | Fill in `staff_routing.yaml` |
| The assistant says "the team will confirm" too often | Add the missing information to `knowledge/clinic_info.md` |
| The assistant replies while staff are handling a chat | For WhatsApp, make sure the webhook is subscribed to **smb_message_echoes** |

The assistant writes what it's doing to the terminal or server log. That's
the first place to look when something seems wrong.

---

## 11. Project files

```
prosurgicare-bot/
├── README.md               This guide
├── .env.example            Template for settings and keys (copy to .env)
├── staff_routing.yaml      Who receives each type of handoff
├── knowledge/
│   ├── clinic_info.md          Clinic information the assistant uses
│   └── conversation_manual.md  The WhatsApp Conversation Training Manual
├── app/
│   ├── main.py             Receives messages from WhatsApp/Instagram
│   ├── conversation.py     The main flow: reply, record, hand off, follow up
│   ├── brain.py            Asks Claude what to reply; the assistant's rules
│   ├── pabau.py            Connection to Pabau
│   ├── meta.py             Reading and sending WhatsApp/Instagram messages
│   ├── store.py            Remembers conversations (data/bot.db)
│   ├── config.py           Reads the settings from .env
│   ├── check_pabau.py      Setup helper: tests the Pabau connection
│   └── try_chat.py         Chat with the assistant in the terminal
├── tests/                  Automated checks
├── requirements.txt        Python packages needed
└── .vscode/                VS Code settings and run buttons
```

### How it works behind the scenes

1. A customer sends a message, and Meta forwards it to the assistant.
2. The assistant waits a few seconds in case the customer sends more.
3. It checks Pabau to see whether this is an existing client.
4. It asks Claude to write a reply. Claude also returns what the customer
   wants, whether a person is needed (and who), how urgent it is, and the
   details collected so far.
5. The reply is sent to the customer.
6. Pabau is updated, and if needed a task is created and the chat is handed
   to staff.

Claude only decides **what to say**. All actions in Pabau are done by fixed
rules in the code, so the assistant can't do anything unexpected in the
clinic's records.

---

## 12. Good to know

- **Privacy:** messages can contain health information. They are sent to Claude
  (Anthropic) to write replies, and stored in Pabau and in `data/bot.db`. Make
  sure the clinic's privacy notice covers this, in line with Jamaica's Data
  Protection Act.
- **If the AI is unavailable:** the customer gets a polite "a member of our team
  will get back to you" message and the chat is passed to the Medspa
  Coordinator.
- **If Pabau is unavailable:** the assistant keeps chatting normally and logs the
  problem.
- **Ideas for later stages:** offering real appointment slots from Pabau,
  sending approved WhatsApp follow-up templates automatically, and a daily
  summary of enquiries for the manager.
