# Deploying ClinicFlow: backend on Railway, website on Vercel

```
patient / staff browser ──▶ Vercel (Next.js, frontend/)  ──/api/* proxy──▶  Railway (FastAPI, backend/)  ──▶  Supabase (Mumbai)
```
The browser only ever talks to the Vercel address. Vercel forwards `/api/*` to Railway (`frontend/next.config.mjs`), so there is no CORS to configure and the Railway address is not used by the website directly.

Deploy the **backend first** (you need its address for Vercel).

## 1. Backend on Railway
1. Railway → **New Project → Deploy from GitHub repo** → pick this repository.
2. Service **Settings → Source → Root Directory = `backend`**. (`backend/railway.json` already sets the start command `uvicorn app.main:app --host 0.0.0.0 --port $PORT` and the health check `/api/health`; Python 3.13 comes from `backend/.python-version`.)
3. Service **Settings → Networking → Generate Domain**. Keep **one replica** (rate limits and the follow-up scheduler run inside the process).
4. Service **Variables** (copy the real values from your local `backend/.env`; never put them in git):

| Variable | Value |
|---|---|
| `DATABASE_URL` | Supabase **transaction pooler**, port **6543** (`postgresql://postgres.<ref>:<password>@aws-0-ap-south-1.pooler.supabase.com:6543/postgres`; remove any `?pgbouncer=true`) |
| `GROQ_API_KEY` | your Groq key |
| `GROQ_MODEL` | `openai/gpt-oss-120b` |
| `LLM_MODE` | `auto` |
| `STAFF_USERNAME` / `STAFF_PASSWORD` | the dashboard login (use a strong password) |
| `JWT_SECRET` | a long random string |
| `PATIENT_TEST_OTP` | the test verification code |
| `TRUST_PROXY_HEADERS` | `true` (real visitor IP for rate limits, behind Vercel and Railway) |
| `CORS_ORIGINS` | `https://<your-project>.vercel.app` |
| `TIMEZONE` | `Asia/Karachi` |
| `LLM_MAX_CALLS_PER_SESSION` | `20` |
| `SCHEDULER_ENABLED` | `true` |

5. After the deploy, open `https://<railway-domain>/api/health`: it must show `"status":"ok","database":"ok"`.

## 2. Website on Vercel
1. Vercel → **Add New → Project** → import the same repository.
2. **Root Directory = `frontend`** (framework: Next.js, detected automatically).
3. **Environment Variables**: `BACKEND_URL` = `https://<railway-domain>` (no trailing slash). Leave `NEXT_PUBLIC_API_URL` unset.
4. Deploy. Open `https://<project>.vercel.app/chat` and `/dashboard`.
5. If you change `BACKEND_URL` later, **redeploy** (it is read at build time).

## 3. Database
The Supabase project already has the tables and data. For a brand-new project run, from `backend/` with `DATABASE_URL` set to the **session pooler (port 5432)**: `python scripts/apply_sql.py schema` and `python scripts/apply_sql.py reference`, then `python scripts/load_clinic_data.py` and `python scripts/add_roman_urdu.py`.

## Before real patients use it
- Change `STAFF_PASSWORD`, `JWT_SECRET`, `PATIENT_TEST_OTP` and rotate the Groq key and database password if they were ever shared or pasted anywhere.
- The repository must not contain `.env` files or patient data (`.gitignore` excludes them, and `backend/scripts/_register_private.py` and `dermatologist/` stay on your PC).
- The test verification code is not real authentication; replace it with a real OTP (WhatsApp/SMS) before production.
- Only one backend replica: do not scale out until rate limits and the scheduler lock use a shared store.

## WhatsApp
See **WHATSAPP.md** (extra Railway variables: WHATSAPP_VERIFY_TOKEN, WHATSAPP_APP_SECRET, WHATSAPP_ACCESS_TOKEN, WHATSAPP_PHONE_NUMBER_ID). The webhook address is the Railway one: /api/whatsapp/webhook.
