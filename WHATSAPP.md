# Connecting WhatsApp (Meta Cloud API)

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
