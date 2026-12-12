# ClinicFlow AI: local prototype for Dr. Sidra Arif (Aesthetic Physician), Jhelum

A complete local web app: **patient chatbot** (`/chat`) + **doctor/admin dashboard** (`/dashboard`), one **FastAPI** backend, **Supabase PostgreSQL**, **Groq** for wording and intent. No WhatsApp, no deployment, no vector database / embeddings / RAG.

> **Test build.** Doctor name, opening hours, slot length, fees and notification lead times are clearly labelled *TEST / not confirmed* until the clinic confirms them (see `docs/OPEN_QUESTIONS_FOR_CLINIC.md`).

```
frontend (Next.js, :3000)  ──HTTP──▶  backend (FastAPI, :8000)  ──SQL──▶  Supabase Postgres
   /chat  /dashboard/*                  business logic, auth, scheduler        source of truth
                                         └──▶ Groq (wording / intent only)
```

## How truth is protected
* **Supabase is the source of truth.** Prices, treatments, slots, appointments, plans come from SQL, never from the LLM, a prompt or frontend code.
* **LLM guardrails.** Keyword rules and SQL handle price/treatment/booking turns. The LLM only (a) classifies intent when rules are unsure and (b) rephrases facts that were already retrieved. A reply containing any number not in the retrieved facts (or the patient's message) is **discarded** and a deterministic answer is used. Booking status, disclaimers, safety redirects are fixed translated strings, never model text. Patient-specific answers never go to the LLM.
* **No diagnosis / prescription / promises.** Medical questions get a fixed redirect to the doctor. A notice is always shown in the chat header and after treatment information.
* **Approval gate.** Anything marked `needs_review` (poster text, poster-only prices, inferred links) is invisible to patients until approved in *Content review*.
* **Double-booking is impossible**: advisory lock per doctor/day + slot re-check + a PostgreSQL exclusion constraint.
* **Privacy**: RLS enabled on every table with no policies (the browser can't read anything even with the anon key); the backend alone talks to the DB; staff routes need a JWT; patient data in chat needs the (test) verification; clinical notes are staff-only.

## What changed in v3 (privacy, menu, form booking, agent)

- **Private chats.** Creating a chat returns a secret token (stored only as a hash). Every chat call needs session id + `X-Session-Token`; anything else is a uniform 404, so one patient can never read or write another patient's chat. Sessions expire after `SESSION_TTL_HOURS`. Appointment status only shows requests made from the same chat.
- **Public vs private.** `/api/public/*` serves clinic-wide, read-only info (menu, open dates, free times, address): no patient data. `/api/chat/*` is private per session. `/api/*` staff routes need the staff login.
- **Doctor decision reaches the patient.** Confirm / cancel / reschedule / no-show posts a message into that patient's chat; the page picks it up within ~8 seconds. "Status?" shows waiting / confirmed / cancelled.
- **Guided menu (no LLM).** Treatment group > treatment > prices > procedure & details (clinic-approved text only, else "clinic to confirm") > Book this.
- **One booking form** instead of a long conversation (name, phone, concern, calendar, free times, note). Server re-validates and locks the slot; one phone number may hold at most `MAX_OPEN_REQUESTS_PER_PHONE` open requests.
- **Token savings / agent.** Hard-coded rules and SQL answer almost everything. Only unplaced messages go to a bounded agent: the LLM picks ONE whitelisted tool (it never writes text), capped at `LLM_MAX_CALLS_PER_SESSION`, identical messages cached. Private tools still demand verification.
- **Many users.** Connection pool (`DB_POOL_MAX`), per-session and per-IP rate limits, verify-attempt limits, advisory locks against double booking and double scheduler runs. In-process rate limits are per worker; use a shared store if you scale out.
- **Upgrade steps:** `python scripts/apply_sql.py schema` (applies migration 002), then restart backend and frontend.

## What changed in v4 (real data, instant booking, WhatsApp-ready, public link)

- **Procedure details from the doctor's voice notes.** `dermatologist/*.ogg` were transcribed (Groq Whisper, transcripts in `docs/voice_note_transcripts/`) and written as clinic-approved `treatment_information` (laser hair removal, acne scars, hair fall, melasma, wrinkles/Botox/threads/Gouri). Poster descriptions are approved too. Prices still come only from the price list. Load/refresh: `python scripts/load_clinic_data.py`.
- **Real patients only.** `python scripts/load_clinic_data.py --patients` deletes ALL patients, appointments, plans, notifications and chats and loads the 41 rows of the daily patient register (37 patients: rows sharing a phone number are one record with both names in the notes). Handwritten numbers flagged `CHECK NUMBER` need verifying. `002_demo_data.sql` is now a no-op.
- **Instant booking.** `confirmation_mode = auto_confirm`: the patient is told "Your appointment is booked", no approval step.
- **Booked times in red.** `/api/public/slots` returns `all` (with `booked`), `/api/public/calendar` marks fully booked days; the calendar shows both in red.
- **Typed questions, WhatsApp-ready.** Typo-tolerant treatment names ("lazer hair remval"), catalog questions ("what treatments u have"), the LLM router runs before "not found", every option can be answered with its number or typed label, and every reply carries `text` (full plain text incl. prices and numbered options). `POST /api/chat/message` accepts `channel: "whatsapp"` (+ `sender_phone`): booking is then asked step by step in text (name → phone → day → time).
- **Public link.** Next.js proxies `/api/*` to the backend (`next.config.mjs`), so one URL serves everything: `ngrok http --url=<your-domain> 3000`. Set `TRUST_PROXY_HEADERS=true` and change `STAFF_PASSWORD`, `JWT_SECRET`, `PATIENT_TEST_OTP` before sharing a link.

## Start after a restart (Windows)
Double-click **`start.bat`** to start the backend, website and public ngrok link (safe to run again: it restarts them). Double-click **`stop.bat`** to stop everything. The frontend is rebuilt only when its files changed (`start.bat -Rebuild` forces it). Logs are in `logs/`.

## AI / human conversation control (dashboard > Inbox)
Per conversation (stored in `chat_sessions.mode`, migration `003_conversation_control.sql`): **AI Automatic**, **Human Only**, **AI Paused** (optionally timed), **Shared AI + Human**. New contacts start on AI Automatic; a phone number that matches an existing patient starts on Human Only (unless staff already chose a mode). A **global AI ON/OFF** switch (sidebar and Inbox) silences the AI everywhere without changing any conversation's mode.
- Every patient message is saved first, then `services/convctl.gate()` decides whether the AI may answer; it is asked again after Groq returns, so a staff takeover during the AI call discards the AI's answer. Staff replying while the AI is automatic pauses the AI. In Shared mode the AI stays quiet for a message staff already replied to.
- Inbox: filters (needs reply, unread, mine, unassigned), manual replies, take over, return to AI, assign (`staff_members`), audit trail (`conversation_events`). Patients see staff messages in their chat within ~3 s. The patient chat has a "My number" button (demo stand-in for the WhatsApp number; registered patients then go to Human Only).
- Check it: `python scripts/control_test.py [base_url]` (30 checks incl. the takeover-during-Groq race; removes its chats). Roman Urdu words and the wrinkle treatments: `python scripts/add_roman_urdu.py`.

## Concurrency and load testing
- **Use Supabase's transaction pooler (port 6543).** Session mode (5432) allows only 15 connections in total and failed under load.
- Reference data (prices, treatments, approved texts, settings) is cached in memory for 60 s and cleared on any staff change. Scripts that edit the database directly show up within 60 s. Appointments, slots, patients and chats are never cached.
- The AI call holds no database connection. Router: low reasoning effort, 500 max tokens, 8 s timeout, one retry on a short rate limit, failures never cached, `LLM_MAX_CALLS_PER_SESSION` is per hour.
- Run `python scripts/load_test.py rules|ai-sim|ai-real|booking` from `backend/` (starts its own server on :8001 and deletes its test data; `ai-real` uses Groq quota).

| Users sending at the same instant (28 Nov 2026) | Typical reply | 95% under | Result |
|---|---|---|---|
| Rules, 10 | 2.1 s | 2.7 s | 30/30 ok |
| Rules, 25 | 3.1 s | 4.3 s | 75/75 ok |
| Rules, 50 | 4.4 s | 6.1 s | 150/150 ok |
| Rules, 100 | 10.6 s | 15.6 s | 300/300 ok |
| Real Groq, 15 | 4.9 s | 5.9 s | 15/15 AI answered |
| Real Groq, 40 | 7.5 s | 9.2 s | 32/40 AI answered (8 hit Groq's limit) |
| Same slot, 20 | - | slowest 18.1 s | 1 booked, 19 "time taken" |

Measured against the backend directly (not through the website or ngrok), database in Tokyo (about 200 ms per query).

**The database has since moved to Mumbai (about 66 ms per query).** Rules, typical / 95% under: 10 users 1.0 / 1.5 s, 25 users 1.2 / 1.5 s, 50 users 1.8 / 2.1 s, 100 users 3.3 / 5.0 s (no failures). Same-slot race (20 users): 1 booked, slowest 6.8 s. Real Groq: 5/5 answered, typical 2.7 s (larger bursts not retested).

## 1. Prerequisites
Python 3.11+, Node 20+, a Supabase project (free tier is fine). Optional: Groq API key.

## 2. Database (Supabase)
1. Supabase → Project Settings → Database → *Connection string (URI)* → copy it (pooler port 6543 or direct 5432).
2. `cp .env.example backend/.env` and paste it as `DATABASE_URL`. (The Supabase *service-role key is not used* and must never go into the frontend.)
3. Create the tables and load data (from `backend/`):
```bash
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python scripts/apply_sql.py schema        # 19 tables, constraints, RLS
python scripts/apply_sql.py reference     # real price list (125 rows) + review flags + settings
python scripts/apply_sql.py demo          # OPTIONAL: fake test patients/appointments (phones 0300000000x)
```
Alternatively paste `supabase/migrations/001_schema.sql` then `supabase/seed/001_reference_data.sql` (and `002_demo_data.sql`) into the Supabase SQL editor. The migration is not re-runnable on a populated database; to reset, drop the `public` tables first.

`backend/scripts/generate_seed.py` regenerates the seed SQL from `supabase/seed/source/price_list_extracted.txt` and asserts all 125 price-list rows were parsed.

## 3. Run the backend
```bash
cd backend && source .venv/bin/activate
# set GROQ_API_KEY and GROQ_MODEL in backend/.env (model id is NOT hard-coded; use the 120B model you have)
uvicorn app.main:app --reload --port 8000
```
Without `GROQ_API_KEY`/`GROQ_MODEL` (or with `LLM_MODE=mock`) the chatbot runs fully on its deterministic engine, which is also the fallback if Groq errors or times out. Health check: <http://localhost:8000/api/health> (API docs at `/docs`).

**Follow-up scheduler**: runs inside the API every `SCHEDULER_INTERVAL_MINUTES` (set `SCHEDULER_ENABLED=false` to disable), or standalone: `python -m app.scheduler` (loop) / `python -m app.scheduler --once`. It creates dashboard notifications for follow-ups due/overdue and upcoming appointments, **idempotently** (unique `dedupe_key`), and never invents a follow-up date.

## 4. Run the frontend
```bash
cd frontend
cp .env.local.example .env.local      # NEXT_PUBLIC_API_URL=http://localhost:8000
npm install
npm run dev                           # http://localhost:3000
```
* Patient chat: <http://localhost:3000/chat>
* Doctor dashboard: <http://localhost:3000/dashboard>: login from `backend/.env` (`STAFF_USERNAME` / `STAFF_PASSWORD`, default `doctor` / `change-me`; **change them**).
* Test identity for "my appointments / my plan": phone of a patient (demo: `0300 0000001`) + code `123456` (`PATIENT_TEST_OTP`). This is a **test mechanism only**; production needs real OTP / Supabase Auth.

## 5. Tests
```bash
cd backend && pytest -q          # 94 tests, ~2 s. Uses DATABASE_URL: point it at a TEST database, never production.
```
Covers: every price-list category against an independent list transcribed from the brief; starting/conditional prices; unknown treatment; English / Roman Urdu / Urdu; new vs existing patient; slot conflicts incl. a concurrency race; reschedule/cancel; doctor leave; notifications; six-month plan; completed vs remaining; duplicate scheduler runs; Groq failure, invented-price rejection, prompt injection; DB outage; access control on every staff route; RLS on all tables; SQL-injection attempts; unapproved content never served. Tests clean up after themselves (rows with phone prefix `0399`).

## 6. Manual walkthrough (≈10 min)
1. `/chat`: *"body peel price"* → "depends on the area; the clinic will confirm". *"full legs laser"* → Rs. 9,000. *"lip filler price"* → "starting at Rs. 35,000". *"I have acne scars"* → Scarlet Laser / CO2 prices + disclaimer; Subcision shown as "clinic will confirm".
2. Try Roman Urdu (*"Hydrafacial signature ki qeemat"*) and Urdu script (*"ہائیڈرا فیشل کی قیمت"*).
3. *"Is this cancer? Which medicine?"* → redirect to the doctor, no advice.
4. Book: *"I want to book an appointment"* → name → phone → concern → date → tap a slot → "request recorded, NOT confirmed".
5. Dashboard → **Appointments**: see the request, **Approve**, **Reschedule** (only free slots), **Cancel**. Overview KPIs change; **Notifications** show the events.
6. Chat → *"show my appointments"* → verify box → `0300 0000001` / `123456` → only that patient's data.
7. Dashboard → **Treatment plans** → *New plan* (6 sessions, frequency in the doctor's words, follow-up date) → *Sessions & follow-up* → mark done → completed/remaining update. **Notifications → Run follow-up check now** twice → second run creates nothing.
8. **Schedule**: edit hours, add leave → those slots vanish from chat. **Content review**: approve/reject information, prices, links; resolve flags. **Settings**: confirmation mode, fees, lead times.
9. **Analytics**: day/week/month charts.

## 7. Layout
```
backend/app/        main.py, config.py, db.py, security.py, scheduler.py
  routers/          chat.py (public)  auth.py  staff.py  admin.py  (staff routes need JWT)
  services/         chat.py booking.py slots.py retrieval.py llm.py i18n.py lang.py dateparse.py notifications.py clinic.py
backend/scripts/    apply_sql.py generate_seed.py approve_dev_content.py transcribe_voice_notes.py
backend/tests/      94 tests
supabase/           migrations/001_schema.sql  seed/001_reference_data.sql  seed/002_demo_data.sql  seed/source/
frontend/app/       chat/  login/  dashboard/{appointments,patients,plans,schedule,notifications,analytics,content-review,settings}
docs/               OPEN_QUESTIONS_FOR_CLINIC.md
```

## 8. Known limitations (be aware before showing the clinic)
* **Groq and Supabase were not reachable from the build sandbox.** All logic was tested on a local PostgreSQL 16 with the mock LLM. The Groq request code and the Supabase connection are written to spec but must be smoke-tested once with your keys (`/api/health`, then a chat). If your Supabase pooler rejects a session setting, use the direct connection string.
* **Voice notes were not transcribed** (no speech model available offline). Until the clinic approves content, chat answers show **prices and concern→treatment lists only**, plus approved treatment info. `python scripts/approve_dev_content.py` marks poster text approved **for local demo only**; `--revert` undoes it. It is not clinic approval.
* Urdu-script matching works for treatment/concern names; in Urdu the chatbot shows all variants of a treatment (not narrowed to a body part).
* Booking in chat by phone number from an **unverified** session attaches to an existing record with that number (any new booking still needs doctor approval); production must verify first.
* One shared staff login and a test patient code are placeholders, not production auth. No password reset, audit log or roles.
* Dates use `Asia/Karachi` wall-clock; weekday 0 = Monday.
* Not built (out of scope per brief): WhatsApp/SMS/email, deployment, payments, patient photos.
