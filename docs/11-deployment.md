# 11 · Free deployment plan

**The frontend goes on Vercel and the backend on a Hugging Face Space, both free.** Nothing here needs a card or a paid tier. This page says how, and what the free plans mean for a live demo in front of judges.

## The shape

```
Judge's browser / phone
   │  https://missing-piece-rho.vercel.app       (Vercel Hobby: the React app, static files, HTTPS, PWA)
   ▼
   │  https://<user>-<space>.hf.space            (Hugging Face Space, Docker, CPU basic: FastAPI + OR-Tools + APScheduler)
   ▼
SQLite file inside the Space (seeded on start)
                     + Sarvam, Gemini (free tiers) · Razorpay (test mode)
```

| Piece | Free service | Why this one |
|---|---|---|
| Frontend | **Vercel Hobby** | Static Vite build, HTTPS (needed for the PWA, service worker and Web Push), global CDN, a deploy for every push |
| Backend | **Hugging Face Space, Docker, CPU basic** | **2 vCPU and 16 GB RAM** for free, no card. Runs a normal Python process, so FastAPI, OR-Tools and APScheduler work as they do locally |
| Database | **SQLite inside the Space** | The demo seeds itself on start and has a reset button anyway, so losing the file on a restart is acceptable |
| Event queue | **None** (no Redis) | Without `REDIS_URL` every step runs directly; the app behaves the same |
| AI | Sarvam, Gemini free tiers | Optional: without keys, keyword rules and templates take over |
| Payments | Razorpay **test mode** | Free; no real money moves |

## Why not Render's free plan

We tried it first, and [`render.yaml`](../render.yaml) still works. But Render's free web service has **0.1 CPU** (a tenth of one core) and 512 MB:

- Start-up took about 45 seconds and a demo reset about 16 seconds (1–2 seconds on a laptop).
- The planner, the AI calls and five background jobs (every 5 to 15 seconds) share that tenth of a core. During a live demo one background job never finished, and every request that reads data waited behind it: the screens said *You're offline* until the service restarted.
- Its health check gives up after 5 seconds and restarts the service, which wipes the demo.

A Space gives 20 times the CPU, doesn't sleep after 15 minutes, and needs no uptime pinger. Render stays documented below as a fallback.

## What the free Space means

| Limit | Effect on Missing Piece | What we do |
|---|---|---|
| **Sleeps after 48 hours** without visits; waking takes a minute or two | Only if nobody opened it for two days | Open it once the day before judging |
| **The disk is not kept** across restarts and rebuilds | The demo day goes back to the seed | This is a demo: it seeds itself on start. Don't rebuild during judging |
| **Hugging Face may restart a Space** (maintenance) | Same as above | **Reset demo data** gives the same clean morning anyway |
| **A build pulls the code at that moment** | New commits don't deploy by themselves | Push to GitHub, then **Settings → Factory rebuild** on the Space |
| **The Space must be public** | Its page shows the Dockerfile and README, never the secrets | Keys stay in **Variables and secrets** |

## Several judges at once

Every visitor shares one demo day. So the hosted copy uses the demo guards (the hosting environment variables are listed below):

- **Presenter lock.** While **Watch the automation** runs, other visitors can watch but can't reset, move the clock or fire Director events. They see a banner saying a presentation is running. The lock lifts by itself if the presenter's tab goes away.
- **Presenter token.** With `DEMO_ADMIN_TOKEN` set, only a browser opened once with the presenter link `https://<your-app>.vercel.app/?presenter=<token>#/live` can reset the demo, move the clock, use the Director bar, switch the AI or start the walkthrough. The token is kept in that browser and removed from the address bar. Everyone else can still use the three apps, and gets a clear message if they press a demo control. **Set it for the hosted copy:** without it, anyone can reset the demo when no presentation is running.
- **Auto reset.** With `DEMO_AUTO_RESET_MINUTES` set, the demo goes back to a clean morning after that long with no changes (and never during a presentation), so the next judge starts fresh. Open screens reload when it happens.

**Why not a separate demo day per visitor?** All tables, the shop clock, five scheduled jobs and several caches are shared and keyed by store, not by visitor. Splitting them would touch most of the backend and multiply memory on a 512 MB server, so the lock, token and auto reset are the safer choice.

## Step by step

### 1. Backend on a Hugging Face Space
1. Sign up at [huggingface.co](https://huggingface.co) (free, no card).
2. **New → Space**:
   - **Space name:** e.g. `missing-piece-api`
   - **SDK:** Docker → **Blank**
   - **Hardware:** CPU basic (free)
   - **Visibility:** Public (a private Space needs a login to call)
3. In the Space, open **Files → Add file → Create a new file** and add the two files from [`deploy/huggingface/`](../deploy/huggingface): `Dockerfile` and `README.md` (replace the README the Space made; its header tells the Space to use Docker on port 7860).
4. **Settings → Variables and secrets → New secret** for each of these:

| Name | Value |
|---|---|
| `GITHUB_TOKEN` | **Only while the GitHub repo is private:** a fine-grained GitHub token with read-only **Contents** access to this one repo (GitHub → Settings → Developer settings → Fine-grained tokens). It is used only while building |
| `APP_URL` | the Vercel URL, e.g. `https://missing-piece-rho.vercel.app` |
| `CORS_ORIGINS` | the same Vercel URL (no trailing slash) |
| `DEMO_ADMIN_TOKEN` | a long random string, kept by the presenter |
| `GEMINI_API_KEY`, `SARVAM_API_KEY` | from `backend/.env` |
| `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` | **test** keys only |
| `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` | a fixed pair, or every restart makes new keys and old phone subscriptions stop working |

   The Dockerfile already sets `DATABASE_URL` (SQLite), `DEMO_MODE`, `DEMO_AUTO_RESET_MINUTES=30`, `STORE_TZ`, `LLM_ENABLED` and `GEMINI_MODEL`; a variable set here wins.
5. The Space builds by itself (about 5 minutes; the log says `Building commit …`). When it says **Running**, open `https://<user>-<space>.hf.space/health` and then `/docs`.

### 2. Frontend on Vercel
1. Vercel → **Add New → Project** → import the repo, then set:
   - **Root Directory:** `frontend`
   - **Framework preset:** Vite (build `npm run build`, output `dist`)
2. Set the environment variable `VITE_API_URL` = `https://<user>-<space>.hf.space` (no trailing slash). Vercel warns that `VITE_` values reach the browser: that's expected, the API address isn't a secret. It is read at build time, so **redeploy** after changing it.
3. Deploy, open the URL, and go through **Landing → Sign in → Live view**.

### 3. Deploying new code
- **Frontend:** every push to `main` redeploys Vercel.
- **Backend:** push to GitHub, then on the Space **Settings → Factory rebuild**. The demo goes back to the morning.

### 4. Before judging
1. Open the hosted app once to make sure the Space is running, then open the presenter link `https://<your-app>.vercel.app/?presenter=<token>#/live` and press **Reset demo data**.
2. Run **Watch the automation** end to end from that browser.
3. Open a customer link on a real phone to check that `APP_URL`, notifications and offline mode work over HTTPS.

## Costs

| | Cost |
|---|---|
| Vercel Hobby, Hugging Face Space (CPU basic), SQLite | ₹0 |
| Sarvam / Gemini | ₹0 within the free tiers; Sarvam answers are saved and reused while the Space runs |
| Razorpay test mode | ₹0 |
| **Total** | **₹0** |

## If something goes wrong

| Symptom | Fix |
|---|---|
| The Space build fails at `git clone` | The repo is private and `GITHUB_TOKEN` is missing, expired or lacks **Contents: read** |
| "Failed to fetch" / CORS error in the console | `CORS_ORIGINS` on the Space must match the Vercel URL exactly (https, no trailing slash). Restart the Space after changing a secret |
| The screens say *You're offline* | Open `https://<user>-<space>.hf.space/health`. If it doesn't answer, the Space is building, sleeping or stopped: check its page |
| Customer links open `localhost` | Set `APP_URL` on the Space to the Vercel URL and restart it |
| A demo button says *Demo controls need the presenter link* | Open the presenter link once in that browser |
| *A presentation is running* banner | Someone is running the walkthrough; it lifts when they stop, or 2 minutes after their tab closes |
| The demo went back to the morning by itself | The Space restarted or was rebuilt, or auto reset ran after 30 idle minutes. Expected |
| New code isn't live | Push, then **Factory rebuild** the Space (a plain restart keeps the old build) |

## Fallback: Render's free plan

1. Render → **New → Blueprint** → pick the repo. [`render.yaml`](../render.yaml) creates one **free** web service:
   - root directory: `backend/` (Python 3.11.9 from `backend/.python-version`)
   - build: `pip install -r requirements.txt`
   - start: `uvicorn main:app --host 0.0.0.0 --port $PORT --proxy-headers`
   - no health check path, on purpose: Render's check gives up after 5 seconds, and on 0.1 CPU a busy moment (start-up, a plan) can take longer. Failed checks make Render restart the service, which wipes the demo data. Render still checks that the port is open, and the uptime pinger calls `/health`
   - if your service was created with a health check path, remove it: Render → service → **Settings → Health Check Path**, clear it and save
2. Set the environment variables (Render → service → Environment):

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

3. Open `https://<service>.onrender.com/health` and then `/docs` to check it's up.


On Render: clear **Settings → Health Check Path** (its 5-second check restarts the busy service and wipes the demo), keep a free uptime pinger on `/health` every 10 minutes (it sleeps after 15 idle minutes), and expect slow plans and the stalls described above. Render's free Postgres expires after 30 days, and Neon's free compute-hours run out under the 30-second reminder job, so SQLite is the choice there too.
