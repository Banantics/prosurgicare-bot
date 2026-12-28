# Prosurgicare Assistant: User Handbook

From getting the software to using it every day.

| | |
|---|---|
| Software version | 0.1.0 |
| Last updated | 28 December 2026 |
| Status | Built and passing its automated tests. Not yet connected to live accounts. |

To test the software, see the [Test Guide](TEST_GUIDE.md).

## Contents

1. [What the software does](#1-what-the-software-does)
2. [What you need](#2-what-you-need)
3. [Get the software](#3-get-the-software)
4. [Install it](#4-install-it)
5. [Add the clinic's information](#5-add-the-clinics-information)
6. [Connect Claude and try it out](#6-connect-claude-and-try-it-out)
7. [Connect Pabau](#7-connect-pabau)
8. [Connect WhatsApp and Instagram](#8-connect-whatsapp-and-instagram)
9. [Go live](#9-go-live)
10. [Everyday use for staff](#10-everyday-use-for-staff)
11. [Looking after the system](#11-looking-after-the-system)
12. [Fixing problems](#12-fixing-problems)
13. [Change history](#13-change-history)

---

## 1. What the software does

The assistant answers Prosurgicare Spa's WhatsApp and Instagram messages. It
answers routine questions, collects customer details, and passes the chat to
staff when a person is needed. It records enquiries and staff tasks in Pabau.

It does **not** confirm bookings, give medical advice, take payments, or
interpret photos and voice notes.

## 2. What you need

- A computer with **Python 3.10 or newer**. VS Code is recommended.
- An **Anthropic (Claude)** account with an API key.
- Admin access to the clinic's **Pabau** account.
- Access to the clinic's **Meta Business** account, WhatsApp number and
  Instagram professional account.
- For going live: a server that is always on, with a public `https://` address.

You can do sections 3 to 6 with only Python and a Claude key.

## 3. Get the software

The software is in a **private** GitHub repository:
<https://github.com/Banantics/prosurgicare-bot>. You must be signed in to a
GitHub account that has been given access.

- **With Git:**

  ```bash
  git clone https://github.com/Banantics/prosurgicare-bot.git
  ```

- **Without Git:** open the page above, choose **Code > Download ZIP**, and
  unzip it. The folder will be called `prosurgicare-bot-main`.

These are deliberately not on GitHub, and should never be added to it. If you
copy the folder from another computer instead, leave them out too:

| Leave out | Why |
|---|---|
| `.venv` | It only works on the computer where it was created |
| `.env` | It holds private keys. Create a new one on each computer |
| `data` | It holds customer conversations. Copy it only when moving the live system |

## 4. Install it

Open a terminal **inside the `prosurgicare-bot` folder**.

**Linux or Mac**

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
cp .env.example .env
```

**Windows**

```powershell
py -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
copy .env.example .env
```

On the computer where the project was built, this is already done. Do not copy
`.env.example` over a `.env` you have already filled in.

The remaining commands are for Linux and Mac. On Windows, replace `.venv/bin/`
with `.venv\Scripts\`.

**Check the installation:**

```bash
.venv/bin/python -m pytest
```

The last line should say that all tests passed.

**In VS Code:** choose **File > Open Folder**, open `prosurgicare-bot` itself,
and install the recommended Python extensions. On Windows, if VS Code does not
find Python, use **Python: Select Interpreter** and choose the one in `.venv`.

## 5. Add the clinic's information

The assistant only knows what is written in the `knowledge` folder.

1. Open `knowledge/clinic_info.md` and replace each `[TO FILL]` with the address,
   hours, services, prices, policies and common questions. Anything left as
   `[TO FILL]` is treated as unknown.
2. Open `knowledge/conversation_manual.md` and paste in the clinic's WhatsApp
   Conversation Training Manual.

Do not put passwords or patient information in these files. Everything in them
is sent to Claude and may be repeated to customers.

## 6. Connect Claude and try it out

1. Sign in at <https://platform.claude.com> and create an API key.
2. Open `.env` and paste the key after `ANTHROPIC_API_KEY=`.
3. Start a practice chat:
   - **VS Code:** Run and Debug > **Chat with the bot in the terminal**
   - **Terminal:**

     ```bash
     .venv/bin/dotenv run -- .venv/bin/python -m app.try_chat
     ```

4. Type as if you were a customer. `reset` starts a new chat and `quit` stops.

This uses your Claude account, which charges for use. Nothing is sent to
WhatsApp, Instagram or Pabau.

> **Why `dotenv run --`?** It loads the Claude key from `.env`. Without it, the
> assistant cannot find the key when started from a terminal. The VS Code
> buttons load the key for you.

## 7. Connect Pabau

1. Create an API key in Pabau with the permissions listed in
   [README, step 5](../README.md#step-5-connect-pabau).
2. In `.env`, fill in `PABAU_COMPANY_ID`, `PABAU_CLIENT_ID` and
   `PABAU_CLIENT_SECRET`.
3. Run the connection check:
   - **VS Code:** Run and Debug > **Check Pabau connection**
   - **Terminal:** `.venv/bin/python -m app.check_pabau`
4. If it tells you to change `PABAU_REGION`, do so. The current setting, `us`,
   is an assumption.
5. Create a Pabau staff user for the assistant. Put its **user id** in `.env` as
   `PABAU_BOT_USER_ID`. **Without this, no staff tasks are created.**
6. In `staff_routing.yaml`, enter a staff id or team id for each of the four
   roles. If a role is blank, its tasks are created unassigned.

## 8. Connect WhatsApp and Instagram

This is done at <https://developers.facebook.com>. Follow
[README, step 6](../README.md#step-6-connect-whatsapp-and-instagram), then check
that these settings are filled in in `.env`:

| Setting | What it is |
|---|---|
| `META_VERIFY_TOKEN` | A long random password you make up |
| `META_APP_SECRET` | The Meta app's secret |
| `INSTAGRAM_APP_SECRET` | Only needed for Instagram API with Instagram Login |
| `WHATSAPP_PHONE_NUMBER_ID` | The clinic's WhatsApp number id |
| `WHATSAPP_ACCESS_TOKEN` | A permanent system user token |
| `INSTAGRAM_ACCOUNT_ID` | The clinic's Instagram account id |
| `INSTAGRAM_ACCESS_TOKEN` | The Instagram access token |

Connect the WhatsApp number in **coexistence** mode, so staff can keep using the
WhatsApp Business app. Subscribe to **smb_message_echoes**, so the assistant
knows when staff have replied.

## 9. Go live

**Start the assistant:**

- **VS Code (for testing):** Run and Debug > **Run bot**
- **Terminal or server:**

  ```bash
  .venv/bin/dotenv run -- .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
  ```

It will not start until `META_VERIFY_TOKEN` and `META_APP_SECRET` are set. Press
`Ctrl+C` to stop it. Run only **one copy** at a time.

Open `http://localhost:8000/health` on the same computer. `{"ok":true}` means the
program is running. It does not prove that Claude, Pabau or Meta are connected.

For live use, whoever manages the server also needs to set up the `https://`
address and make the assistant restart automatically after a reboot or crash.
The software does not do either by itself.

**Before accepting real customers:**

- [ ] No important `[TO FILL]` entries remain in `knowledge`
- [ ] The Training Manual has been added
- [ ] The Pabau check connects and reports no missing permissions
- [ ] `PABAU_BOT_USER_ID` and all four staff roles are set
- [ ] The automated and live tests in the [Test Guide](TEST_GUIDE.md) pass
- [ ] Staff know where handoff tasks appear and who watches for **URGENT** ones
- [ ] The clinic's privacy notice covers the assistant
- [ ] Backups are set up

## 10. Everyday use for staff

### When a chat is handed to you

1. Find the task in Pabau. It has the customer's details, a summary and the
   recent conversation.
2. Reply in the **WhatsApp Business app** or the **Instagram inbox**.
3. The assistant stays quiet while you handle the chat.

| Customer needs | Task goes to |
|---|---|
| Treatment advice or a consultation | Medspa Coordinator |
| To book, change or cancel | Booking Coordinator |
| Help with a medical concern | Clinical Team |
| To make a complaint or complex request | Manager |

> **Urgent cases:** the task title starts with **URGENT** and it is due in 30
> minutes. The Pabau task is the only alert the assistant sends, so someone must
> be watching for these.

### Taking over a chat yourself

Just reply to the customer. The assistant steps back automatically.

### When the assistant returns

After 24 hours without a staff message, it will answer the customer's next
message. It does not send anything on its own.

### Follow-ups

If an interested customer goes quiet for 24 hours, the Medspa Coordinator gets
a **Follow up** task. WhatsApp's 24-hour limit will normally have passed, so use
an approved template message or call.

### Bookings

The assistant only collects preferred times. A coordinator must always check the
diary and confirm the appointment.

## 11. Looking after the system

Restart the assistant after any of these changes.

| To change | Edit |
|---|---|
| Prices, services, hours, FAQs | `knowledge/clinic_info.md` |
| Tone and wording | `knowledge/conversation_manual.md` |
| Who receives tasks | `staff_routing.yaml` |
| Quiet time after staff reply | `HANDOFF_QUIET_HOURS` in `.env` |
| When follow-ups are created | `FOLLOW_UP_AFTER_HOURS` in `.env` |
| Speed or care of replies | `CLAUDE_EFFORT` in `.env`: `low`, `medium` or `high` |

**Backups:** stop the assistant, copy the whole `data` folder somewhere secure,
then start it again. It contains private customer conversations.

**Updating the software:** back up `data`, `.env`, `knowledge` and
`staff_routing.yaml`. Replace the program files, keep those four, run the install
command from section 4 again (`pip install` only), run the tests, and restart.

**Keys:** never share `.env` or send it by email or chat. If a key may have been
seen by someone else, replace it in the service it came from.

## 12. Fixing problems

Look first at the messages in the terminal or server log.

| Problem | What to do |
|---|---|
| Practice chat shows an authentication error or never answers | Check `ANTHROPIC_API_KEY`, and use the `dotenv run --` command from section 6 |
| It says "Set META_VERIFY_TOKEN and META_APP_SECRET" | Fill in both in `.env`. The practice chat does not need them |
| Every customer gets "A member of our team will get back to you" | Claude is not answering properly. Check the log, key and account credit |
| Customers get no reply | Check that the assistant is running, the Meta app is Live, and the tokens are valid |
| Meta cannot verify the webhook | The token typed into Meta must exactly match `META_VERIFY_TOKEN` |
| "Rejected a webhook with a bad signature" | Check `META_APP_SECRET` and, if used, `INSTAGRAM_APP_SECRET` |
| No tasks in Pabau | Check `PABAU_BOT_USER_ID`, then run the Pabau check |
| Tasks are not assigned | Fill in `staff_routing.yaml` and restart |
| It keeps saying the team will confirm | Add the missing facts to `knowledge/clinic_info.md` and restart |
| It replies while staff are handling a WhatsApp chat | Subscribe to `smb_message_echoes` in Meta |

## 13. Change history

| Date | Software | Change |
|---|---|---|
| 28 December 2026 | 0.1.0 | First edition |
| 28 December 2026 | 0.1.0 | Added how to download from GitHub |
