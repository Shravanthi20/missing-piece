# 11 · Free deployment plan

**Yes: the frontend goes on Vercel and the backend on Render, both on free plans.** Nothing here needs a card or a paid tier. This page says how, and what the free plans mean for a live demo in front of judges.

## The shape

```
Judge's browser / phone
   │  https://missing-piece.vercel.app        (Vercel Hobby: the React app, static files, HTTPS, PWA)
   ▼
   │  https://missing-piece-api.onrender.com  (Render Free web service: FastAPI + OR-Tools + APScheduler)
   ▼
SQLite file on the Render instance (seeded on start)
                     + Sarvam, Gemini (free tiers) · Razorpay (test mode)
```

| Piece | Free service | Why this one |
|---|---|---|
| Frontend | **Vercel Hobby** | Static Vite build, HTTPS (needed for the PWA, service worker and Web Push), global CDN, a deploy for every push |
| Backend | **Render Free web service** | Runs a normal Python process: FastAPI, OR-Tools wheels and APScheduler work as they do locally |
| Database | **SQLite on the Render instance** | The demo seeds itself on start and has a reset button anyway, so losing the file on a restart is acceptable (see below) |
| Event queue | **None** (no Redis) | Without `REDIS_URL` every step runs directly; the app behaves the same |
| Keep-alive | **cron-job.org** or **UptimeRobot** free | Pings `GET /health` every 10 minutes so the backend doesn't sleep during judging |
| AI | Sarvam, Gemini free tiers | Optional: without keys, keyword rules and templates take over |
| Payments | Razorpay **test mode** | Free; no real money moves |

## What the free plans mean

From [Render's free plan docs](https://render.com/docs/free):

| Limit | Effect on Missing Piece | What we do |
|---|---|---|
| **Sleeps after 15 minutes** with no traffic; waking takes up to a minute | The first judge waits a minute. Reminders, the 7 PM check and the booked-job check don't run while it sleeps | A free uptime pinger hits `/health` every 10 minutes |
| **750 free instance hours a month** | One service running all month is about 744 hours, so it fits. A second free service would not | Only one Render service. Pause the pinger after judging |
| **512 MB RAM, 0.1 CPU** | Fits in memory: about 160 MB after start and 166 MB at peak after a reset and a full re-plan, measured locally. OR-Tools solves are several times slower than on a laptop | Rehearse on the hosted copy and note the real times. The walkthrough holds the clock, so slow solves don't change what it shows |
| **The disk is wiped** on every redeploy, restart or sleep | The demo day goes back to the seed | This is a demo: it seeds itself on start. Don't redeploy during judging |
| **Render may restart a free service at any time** | Same as above | **Reset demo data** gives the same clean morning anyway |

**Why not a free Postgres?**
- **Render's free Postgres** [expires after 30 days](https://render.com/changelog/free-postgresql-instances-now-expire-after-30-days-previously-90) and is deleted 14 days later.
- **[Neon's free plan](https://neon.com/faqs/free-plan-limits-and-quotas)** gives about 100 compute-hours a month and sleeps after 5 minutes idle. But the 30-second reminder job keeps it awake, so the allowance would run out in under three weeks.

SQLite on the instance is simpler and costs nothing. The 5 PostgreSQL-only tests (row locks) still run in CI against a real PostgreSQL.

## Several judges at once

Every visitor shares one demo day. So the hosted copy uses the demo guards (the hosting environment variables are listed below):

- **Presenter lock.** While **Watch the automation** runs, other visitors can watch but can't reset, move the clock or fire Director events. They see a banner saying a presentation is running. The lock lifts by itself if the presenter's tab goes away.
- **Presenter token.** With `DEMO_ADMIN_TOKEN` set, only a browser opened once with the presenter link `https://<your-app>.vercel.app/?presenter=<token>#/live` can reset the demo, move the clock, use the Director bar, switch the AI or start the walkthrough. The token is kept in that browser and removed from the address bar. Everyone else can still use the three apps, and gets a clear message if they press a demo control. **Set it for the hosted copy:** without it, anyone can reset the demo when no presentation is running.
- **Auto reset.** With `DEMO_AUTO_RESET_MINUTES` set, the demo goes back to a clean morning after that long with no changes (and never during a presentation), so the next judge starts fresh. Open screens reload when it happens.

**Why not a separate demo day per visitor?** All tables, the shop clock, five scheduled jobs and several caches are shared and keyed by store, not by visitor. Splitting them would touch most of the backend and multiply memory on a 512 MB server, so the lock, token and auto reset are the safer choice.

## Step by step

### 1. Backend on Render
1. Push the repo to GitHub (it is public already).
2. Render → **New → Blueprint** → pick the repo. [`render.yaml`](../render.yaml) creates one **free** web service:
   - root directory: `backend/` (Python 3.11.9 from `backend/.python-version`)
   - build: `pip install -r requirements.txt`
   - start: `uvicorn main:app --host 0.0.0.0 --port $PORT --proxy-headers`
   - no health check path, on purpose: Render's check gives up after 5 seconds, and on 0.1 CPU a busy moment (start-up, a plan) can take longer. Failed checks make Render restart the service, which wipes the demo data. Render still checks that the port is open, and the uptime pinger calls `/health`
   - if your service was created with a health check path, remove it: Render → service → **Settings → Health Check Path**, clear it and save
3. Set the environment variables (Render → service → Environment):

| Variable | Value |
|---|---|
| `DATABASE_URL` | `sqlite:///./missing_piece.db` |
| `CORS_ORIGINS` | `https://<your-app>.vercel.app` (no trailing slash; unset allows any origin) |
| `APP_URL` | `https://<your-app>.vercel.app` (customer links in texts open here) |
| `DEMO_MODE` | `true` |
| `DEMO_ADMIN_TOKEN` | a long random string, kept by the presenter |
| `DEMO_AUTO_RESET_MINUTES` | `30` (already set in `render.yaml`) |
| `STORE_TZ` | `Asia/Kolkata` |
| `GEMINI_API_KEY`, `SARVAM_API_KEY` | optional (free tiers) |
| `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` | optional, **test** keys only |
| `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT` | set them, or every restart makes new keys and old phone subscriptions stop working |

4. Open `https://<service>.onrender.com/health` and then `/docs` to check it's up.

### 2. Frontend on Vercel
1. Vercel → **Add New → Project** → import the repo, then set:
   - **Root Directory:** `frontend`
   - **Framework preset:** Vite (build `npm run build`, output `dist`)
2. Add the environment variable `VITE_API_URL` = `https://<service>.onrender.com`. It is read at build time, so redeploy after changing it.
3. Deploy, open the URL, and go through **Landing → Sign in → Live view**.

### 3. Keep it awake during judging
Create a free monitor on [cron-job.org](https://cron-job.org) or UptimeRobot:
- **URL:** `https://<service>.onrender.com/health`
- **Interval:** every 10 minutes

Start it a few hours before judging and pause it afterwards to save instance hours.

### 4. Before judging
1. Open the hosted app once to wake it, then press **Reset demo data**.
2. Run the walkthrough end to end on the hosted copy, from the presenter's browser (`?presenter=<token>`):

   ```bash
   python e2e/presenter_walkthrough.py --url https://<your-app>.vercel.app --runs 1
   ```

3. Open a customer link on a real phone to check that `APP_URL`, notifications and offline mode work over HTTPS.
4. Put the Vercel URL at the top of the README.

## Costs

| | Cost |
|---|---|
| Vercel Hobby, Render Free, the uptime pinger, SQLite | ₹0 |
| Sarvam / Gemini | ₹0 within the free tiers; Sarvam answers are saved and reused, so repeat demos make no new calls |
| Razorpay test mode | ₹0 |
| **Total** | **₹0** |

## If something goes wrong

| Symptom | Fix |
|---|---|
| The first load hangs for up to a minute | The backend was asleep. Check the pinger is running |
| Render emails *HTTP health check failed (timed out after 5 seconds)* | The 0.1 CPU was busy (starting up or planning). Clear **Settings → Health Check Path** on Render so a busy moment doesn't restart the service |
| Every click feels about a quarter of a second slow | Render's default region is Oregon (US). A service in **Singapore** is closer to India, but Render can't move a service: create a new one there and update `VITE_API_URL` on Vercel |
| "Failed to fetch" / CORS error in the console | `CORS_ORIGINS` on Render must match the Vercel URL exactly (https, no trailing slash) |
| Customer links open `localhost` | Set `APP_URL` on Render to the Vercel URL and redeploy |
| A demo button says *Demo controls need the presenter link* | Open the presenter link once in that browser |
| *A presentation is running* banner | Someone is running the walkthrough; it lifts when they stop, or 2 minutes after their tab closes |
| The demo went back to the morning by itself | Render restarted or slept the service, or auto reset ran. Expected on the free plan |
| Free hours ran out | Only one Render free service may run all month. Pause the pinger when not demoing |
