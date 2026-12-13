# Connecting WhatsApp

Two ways are supported. **WAHA is the one in use** (set `WAHA_URL` on the backend); the Meta Cloud API section further down
stays as an alternative.

# Option A: WAHA gateway on Railway (recommended here)

```
patient's WhatsApp ─▶ your clinic WhatsApp number (phone) ─▶ WAHA service (Railway) ─webhook─▶ backend /api/whatsapp/waha ─▶ same chat engine
patient's WhatsApp ◀─ your clinic WhatsApp number ◀──────── WAHA  /api/sendText ◀────────────── backend (AI reply, staff reply, appointment updates)
```
WAHA (https://waha.devlike.pro) logs in to a normal WhatsApp number like WhatsApp Web (you scan a QR code once) and turns it
into an HTTP API. No Meta business account, no templates, no 24-hour window.

> **Risk:** WAHA is not an official WhatsApp product. WhatsApp can block numbers it sees as automated, especially for bulk or
> unsolicited messages. Use a dedicated clinic number, only reply to people who message you, and keep a backup plan (Option B).

## 1. Add the WAHA service to the same Railway project
Railway → your project → **+ Create → Docker Image** → `devlikeapro/waha:latest`. Then on the new service:
- **Volumes → Add volume**, mount path **`/app/.sessions`** (keeps the WhatsApp login after redeploys; without it you must
  scan the QR again every deploy).
- **Variables** (make up long random values for the secrets):

| Variable | Value |
|---|---|
| `PORT` | `3000` |
| `WAHA_API_KEY` | a random secret (the backend uses the same value) |
| `WAHA_DASHBOARD_USERNAME` / `WAHA_DASHBOARD_PASSWORD` | your login for the WAHA dashboard |
| `WHATSAPP_SWAGGER_USERNAME` / `WHATSAPP_SWAGGER_PASSWORD` | same as the dashboard login |
| `WHATSAPP_DEFAULT_ENGINE` | `GOWS` (light; `WEBJS` needs Chrome and more memory) |
| `WHATSAPP_HOOK_URL` | `https://dermatologist-production.up.railway.app/api/whatsapp/waha` |
| `WHATSAPP_HOOK_EVENTS` | `message,session.status` |
| `WHATSAPP_HOOK_HMAC_KEY` | a random secret (the backend uses the same value) |
| `WHATSAPP_RESTART_ALL_SESSIONS` | `True` (reconnects the session after a redeploy) |

- **Settings → Networking → Generate Domain**, target port **3000**. You need it to open the dashboard and scan the QR.
- Choose the same region as the backend.

## 2. Add three variables to the backend service, then redeploy it
| Variable | Value |
|---|---|
| `WAHA_URL` | the WAHA domain from step 1, e.g. `https://waha-production-xxxx.up.railway.app` (no `/` at the end) |
| `WAHA_API_KEY` | same as on WAHA |
| `WAHA_WEBHOOK_SECRET` | same as `WHATSAPP_HOOK_HMAC_KEY` on WAHA |

(`WAHA_SESSION` defaults to `default`. The Meta `WHATSAPP_*` variables are not needed.)

## 3. Connect the clinic's WhatsApp number
Open `https://<waha domain>/dashboard`, log in, enter the API key when it asks, **start the `default` session**, then on the
clinic phone: WhatsApp → **Linked devices → Link a device** → scan the QR. The session should turn **WORKING**.

## 4. Test
From another phone, send "hi" to the clinic number. You should get the menu back, and the chat appears in the dashboard
**Inbox** with the WhatsApp tag.
If nothing comes back: WAHA dashboard → session status; Railway → backend logs (look for `WAHA session default: WORKING` and
`/api/whatsapp/waha` 200; a 403 there means `WAHA_WEBHOOK_SECRET` ≠ `WHATSAPP_HOOK_HMAC_KEY`); Inbox → a red delivery error
means the backend could not send (`WAHA HTTP 401` = wrong `WAHA_API_KEY`).

## How it behaves with WAHA
- Same brain and the same AI/Human modes, global AI switch and Inbox as the website and the Meta option.
- Only direct chats are answered. Groups, status updates, channels and messages sent from the clinic phone itself are ignored.
  (Staff can still reply from the phone; those messages are not shown in the Inbox.)
- Patients are recognised by number: a number matching a patient record is linked and starts on **Human Only**. When WhatsApp
  hides a number (`@lid` ids), the backend asks WAHA for it; if it stays hidden the chat still works, just unlinked.
- Duplicate webhook deliveries are ignored; the webhook rejects calls without the HMAC signature (or `?token=<secret>`).
- If the session is disconnected, replies are retried for a few minutes and then shown as failed in the Inbox.
- **Anti-blocking** (follows WAHA's "How to avoid blocking"): every reply is sent like a person would: mark the message
  *seen* → show *typing…* for a random time based on the message length (2–8 s) → stop typing → send. Several messages to the
  same chat go one at a time with a random 2–5 s pause; the clinic number never sends two messages in the same second; at most
  30 messages per chat per hour (safety cap); the bot only ever replies to people who wrote first (no broadcasts). If WhatsApp
  limits the number (errors 463/475, "CAPPED") nothing is retried: the Inbox shows it — wait, don't restart or re-scan.
  Tunable in the backend variables: `WAHA_TYPING`, `WAHA_TYPING_MIN_SECONDS`, `WAHA_TYPING_MAX_SECONDS`, `WAHA_GAP_MIN_SECONDS`,
  `WAHA_GAP_MAX_SECONDS`, `WAHA_GLOBAL_GAP_SECONDS`, `WAHA_MAX_PER_CHAT_PER_HOUR`.
- Replies go back to the exact chat id the patient wrote from (also `@lid`), as WAHA recommends.
- Tested with `python scripts/waha_test.py` (fake WAHA, 28 checks).

---

# Option B: Meta WhatsApp Cloud API (official)


```
patient's WhatsApp ──▶ Meta ──webhook──▶ Railway backend  /api/whatsapp/webhook ──▶ same chat engine as the website
patient's WhatsApp ◀── Meta ◀──send────  Railway backend (AI reply, staff reply from the Inbox, appointment updates)
```
The webhook address goes **straight to Railway** (not through Vercel):
`https://dermatologist-production.up.railway.app/api/whatsapp/webhook`

## 1. Collect four values from Meta (developers.facebook.com → your app)
| Value | Where | Railway variable |
|---|---|---|
| Phone number ID | **WhatsApp → API Setup** ("Phone number ID" under the From number) | `WHATSAPP_PHONE_NUMBER_ID` |
| App secret | **App settings → Basic → App secret → Show** | `WHATSAPP_APP_SECRET` |
| Permanent access token | see below | `WHATSAPP_ACCESS_TOKEN` |
| Verify token | a secret string **you invent** (any text); you type the same text in Meta and in Railway | `WHATSAPP_VERIFY_TOKEN` |

**Permanent token** (the one on the API Setup page expires after 24 h; use it only for a first test): business.facebook.com → **Business settings → Users → System users → Add** (role Admin) → **Add assets**: your app (full control) and your WhatsApp account → **Generate token**: choose the app, tick `whatsapp_business_messaging` and `whatsapp_business_management`, expiry **Never**.

## 2. Add the variables in Railway, then redeploy
`WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, and `WHATSAPP_API_VERSION=v23.0`. Check `https://dermatologist-production.up.railway.app/api/health` is still ok.

## 3. Register the webhook in Meta
**WhatsApp → Configuration → Webhook → Edit**: Callback URL = the Railway address above, Verify token = your `WHATSAPP_VERIFY_TOKEN` → **Verify and save**. Then **Webhook fields → Manage → subscribe to `messages`**.

## 4. Test
**WhatsApp → API Setup**: add your own phone under "To" (Meta sends a code), then send a message from that phone to the test number. You should get the menu back, and the chat appears in the dashboard **Inbox** with a green WhatsApp tag.

## How it behaves
- Same brain as the website: fixed rules first, Groq only for unclear messages; options are numbered ("reply 2"); booking is asked step by step (name → day → time); Roman Urdu, Urdu and English work.
- **The sender's number is trusted** (Meta proves it): no verification code on WhatsApp. A number matching a patient in the database is linked to that patient and starts on **Human Only** (staff reply from the Inbox; the AI stays silent). Unknown numbers start on **AI Automatic**. All four modes and the global AI switch work exactly as on the website.
- Staff replies, appointment confirmed/cancelled/rescheduled messages and AI replies are queued in `wa_outbox`, sent immediately and retried if Meta is busy. A permanent failure is shown in the Inbox.
- **24-hour rule:** WhatsApp allows free-text messages only within 24 hours of the patient's last message. After that a send fails (the Inbox shows it); the patient must write first, or you need an approved *message template* (not built yet).
- Photos, voice notes and other non-text messages get a short "please type your question" reply.
- Duplicate deliveries by Meta are ignored; the webhook rejects calls without a valid Meta signature.

## Going live (real patients)
- Add the clinic's real WhatsApp number (WhatsApp → API Setup → Add phone number). A number already used in the normal WhatsApp or WhatsApp Business app must be moved/removed first: use a new SIM, or ask Meta about "coexistence".
- Get the display name approved; complete **business verification** in Business settings (needed for higher limits); add a payment method.
- Switch the Meta app from **Development** to **Live** (the toggle at the top of the app dashboard). Until then only the people you added as test recipients can chat.
- Re-check Meta's current pricing for conversations before launch.
