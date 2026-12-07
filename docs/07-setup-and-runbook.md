# 7 · Setup and runbook

## Prerequisites

| Tool | Version |
|------|---------|
| Python | 3.11+ |
| Node.js | 18+ |
| PostgreSQL | 16 (Docker or a local install) |
| Docker Desktop | optional, for Postgres and Redis |

## 1. Database

**Option A: Docker**

```powershell
Copy-Item .env.example .env       # then set POSTGRES_PASSWORD in .env
docker compose up -d postgres
```

**Option B: local PostgreSQL**

Create a database called `missing_piece` and note the `postgres` user's password.

**Option C: no Postgres (quick look only)**

Set `DATABASE_URL=sqlite:///./missing_piece.db` in `backend/.env`. Everything in Spot works; the Source row-lock test needs Postgres.

## 2. Backend

```powershell
cd backend
pip install -r requirements.txt
Copy-Item .env.example .env       # set DATABASE_URL (and an LLM key if you have one)
python seed.py                    # drop and reload the demo data
uvicorn main:app --reload --port 8000
```

API docs: http://localhost:8000/docs. On start-up the server creates any missing tables and seeds an empty database, so `python seed.py` is only needed to reset.

## 3. Frontend

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. Vite proxies the API paths to port 8000.

## Environment variables (`backend/.env`)

| Variable | Default | Meaning |
|----------|---------|---------|
| `DATABASE_URL` | `postgresql://postgres:postgres@localhost:5432/missing_piece` | SQLAlchemy URL |
| `LLM_ENABLED` | `true` | Master switch for the AI layer |
| `LLM_TIMEOUT_SECONDS` | `3.0` | AI time budget before the fallback answers |
| `GEMINI_API_KEY` | empty | Used first if set |
| `OPENAI_API_KEY` | empty | Used if no Gemini key |
| `GEMINI_MODEL` / `OPENAI_MODEL` | `gemini-3.5-flash-lite` / `gpt-4o-mini` | Model names. `gemini-2.0-flash` and `gemini-2.5-flash` are retired for new users. `gemini-3.1-flash-lite` was slow and over its free quota in December 2026 tests; `gemini-3.5-flash-lite` answered in about 1–4 s. Each model has its own free quota, so switching models also helps after a 429. The free Gemini tier allows 15 requests a minute: plenty for the demo; turn on billing for heavy rehearsals |
| `IDLE_BAY_COST_PER_HOUR_INR` | `3125.0` | ₹ per idle bay-hour |
| `LOANER_CAR_COST_INR` | `1250.0` | Wait cost (₹) when a promise is missed |
| `APP_URL` | `http://localhost:5173` | Where customers' private links point; set to a public tunnel URL to open them on other phones |
| `DEMO_MODE` | `true` | Enables `POST /demo/reset`; set `false` outside demos |
| `RAZORPAY_KEY_ID` / `RAZORPAY_KEY_SECRET` | empty | Razorpay **test** keys (`rzp_test_…`) for the customer checkout. Empty hides payment; live keys are refused |
| `SARVAM_API_KEY` | empty | Sarvam AI key for the technician's voice notes (speech-to-text in Hindi, Kannada, Tamil, English) and for translating the chat assistant's fallback answers. Empty turns the mic off; typing still works |
| `SARVAM_STT_MODEL` | `saaras:v4` | Sarvam speech-to-text model |
| `CORS_ORIGINS` | `*` | Browser origins allowed to call the API, comma separated. Set to the web app's address when hosted |
| `DEMO_ADMIN_TOKEN` | empty | When set, demo controls (reset, shop clock, Director, AI switch, walkthrough) need the presenter link `?presenter=<token>`. Empty = as before |
| `DEMO_AUTO_RESET_MINUTES` | `0` (off) | Back to a clean morning after this many minutes with no changes and no presentation running |

The web app reads one build-time variable, `VITE_API_URL` (in `frontend/.env` or the host's settings): the API's address when it is on another origin. Empty uses the same origin and the Vite proxy, as in local development.

`backend/.env` is loaded from the backend folder wherever you start the server. Never commit `.env` files (they are in `.gitignore`).

## Tests

```powershell
cd backend
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = "1"
python -m pytest -q
```

Tests use their own SQLite file and switch the AI off, so they need no network or keys. GitHub Actions runs them on every push (`.github/workflows/checks.yml`), with the PostgreSQL-only tests against a real PostgreSQL, and builds the web app.

Evidence scripts, from `backend/`: `python -m scripts.scenarios` (methods compared on replayed stalls), `python -m scripts.scale` (solve time as the shop grows), `python -m scripts.note_eval` (how notes are read, and misleading notes refused).

```powershell
cd frontend
npm run build
```

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| `password authentication failed for user "postgres"` on start-up | The password in `DATABASE_URL` doesn't match your Postgres. Use the password you set for Docker (`.env`) or for your local install |
| `connection refused` on port 5432 | Postgres isn't running: `docker compose up -d postgres`, or start the Windows service `postgresql-x64-*` |
| Screen says "Can't reach the API" | The backend isn't on port 8000; start `uvicorn` |
| `column stalls.confidence does not exist` | An old database; restart the server (it adds the column) or run `python seed.py` |
| Note always "Read by keyword rules" | No LLM key, or the AI switch is off. That's expected; it's the fail-safe |
| Blank page after editing many files at once | Vite cached a half-written file; restart `npm run dev` |
| Night check shows no warnings | It checks **tomorrow**; seed data dates are relative to the day you seeded. Reset the demo data |

## Hosting

See [11 · Free deployment plan](11-deployment.md): the web app on Vercel and the API on a Hugging Face Space, both free (Render is the fallback).

## Resetting for a rehearsal

Tap **Reset demo data** in the sidebar, or `POST /demo/reset`, or `python seed.py`.
