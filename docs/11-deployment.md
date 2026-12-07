# 11 · Deployment plan

**The frontend runs on Vercel (free) and the backend on Azure App Service, paid from the Azure for Students credit.** Nobody pays anything: Azure for Students has no card on file and a spending limit that can't be turned off without one. This page says how, what it costs, and what we tried first.

Live: web app `https://missing-piece-rho.vercel.app` · API `https://missing-piece-h8c9aucqe5cddfgg.centralindia-01.azurewebsites.net`

## The shape

```
Judge's browser / phone
   │  https://missing-piece-rho.vercel.app            (Vercel Hobby: the React app, static files, HTTPS, PWA)
   ▼
   │  https://<app>.centralindia-01.azurewebsites.net  (Azure App Service, Linux, Basic B1: FastAPI + OR-Tools + APScheduler)
   ▼
SQLite file on the app's disk (seeded on start)
                     + Sarvam, Gemini (free tiers) · Razorpay (test mode)
```

| Piece | Service | Why this one |
|---|---|---|
| Frontend | **Vercel Hobby** (free) | Static Vite build, HTTPS (needed for the PWA, service worker and Web Push), global CDN, a deploy for every push |
| Backend | **Azure App Service, Linux, Basic B1**, Central India | 1 vCPU and 1.75 GB, **Always On** (never sleeps, so the background jobs keep running), HTTPS included, close to India. Runs the code as it is: Python 3.11, `requirements.txt`, no Dockerfile |
| Database | **SQLite on the app's disk** | The demo seeds itself on start and has a reset button anyway |
| Event queue | **None** (no Redis) | Without `REDIS_URL` every step runs directly; the app behaves the same |
| AI | Sarvam, Gemini free tiers | Optional: without keys, keyword rules and templates take over |
| Payments | Razorpay **test mode** | Free; no real money moves |

## What it costs

| | Cost |
|---|---|
| Vercel Hobby | ₹0 |
| Azure App Service **Basic B1** (Central India) | ₹1.498 an hour, about **₹1,093 a month**, taken from the $100 Azure for Students credit (about 7½ months of B1) |
| Sarvam / Gemini | ₹0 within the free tiers |
| Razorpay test mode | ₹0 |
| **Paid by us** | **₹0** |

B1 is a fixed hourly price: it doesn't grow with traffic or CPU use. To keep it that way:

- **Application Insights: off.** It bills by the amount of data it logs.
- **One instance**, no autoscale, and no other plan. Standard and Premium plans cost ₹5,000 to ₹2,50,000 a month and would use the credit up in weeks.
- **Budget alert:** Cost Management → Budgets → $20 a month, emails at 50% and 100%.
- **Spending limit:** Subscriptions → Azure for Students → Overview shows *Spending limit: On*. Never add a card. When the credit runs out, Azure stops the app; nothing is billed.
- **After the hackathon:** delete the resource group. Turning Always On off doesn't stop the B1 charge; the plan costs the same whether the app runs or not.

## What we tried first, and why we moved

| Host | What happened |
|---|---|
| **Render, free web service** (0.1 CPU, 512 MB) | Start-up took about 45 seconds and a demo reset about 16 (1–2 on a laptop). The planner, the AI calls and five background jobs (every 5 to 15 seconds) share a tenth of a core. During a live demo one background job never finished, and every request that reads data waited behind it: the screens said *You're offline*. Its health check also restarts a busy service after 5 seconds, which wipes the demo. [`render.yaml`](../render.yaml) still works as a fallback (below) |
| **Hugging Face Spaces** (Docker, 2 vCPU) | Since mid-2026, Docker and Gradio Spaces need a paid plan, even on the basic CPU. Only static Spaces are free |
| **Azure App Service B1** | 10 times Render's CPU and never sleeps. Every read answers in about 0.3–0.6 seconds from India, and ten at once (the Live view) finish within about 1.2 seconds |

## Several judges at once

Every visitor shares one demo day. So the hosted copy uses the demo guards (the hosting environment variables are listed below):

- **Presenter lock.** While **Watch the automation** runs, other visitors can watch but can't reset, move the clock or fire Director events. They see a banner saying a presentation is running. The lock lifts by itself if the presenter's tab goes away.
- **Presenter token.** With `DEMO_ADMIN_TOKEN` set, only a browser opened once with the presenter link `https://<your-app>.vercel.app/?presenter=<token>#/live` can reset the demo, move the clock, use the Director bar, switch the AI or start the walkthrough. The token is kept in that browser and removed from the address bar. Everyone else can still use the three apps, and gets a clear message if they press a demo control. **Set it for the hosted copy:** without it, anyone can reset the demo when no presentation is running.
- **Auto reset.** With `DEMO_AUTO_RESET_MINUTES` set, the demo goes back to a clean morning after that long with no changes (and never during a presentation), so the next judge starts fresh. Open screens reload when it happens.

**Why not a separate demo day per visitor?** All tables, the shop clock, five scheduled jobs and several caches are shared and keyed by store, not by visitor. Splitting them would touch most of the backend and multiply memory on a small server, so the lock, token and auto reset are the safer choice.

## Step by step

### 1. Get Azure for Students
1. Go to **azure.microsoft.com/free/students** and sign in with a Microsoft account. Verify with your **college email**. It doesn't have to match your GitHub account, and the GitHub Student Pack isn't needed.
2. You get $100 of credit for 12 months, with no card.
3. Check: portal.azure.com → **Subscriptions** shows **Azure for Students**, and **Cost Management** shows the remaining credit.

### 2. Create the Web App
Portal → **Create a resource → Web App**:

| Field | Value |
|---|---|
| Subscription | Azure for Students |
| Resource group | new, e.g. `missing-piece_group` |
| Name | e.g. `missing-piece` |
| Publish | **Code** |
| Runtime stack | **Python 3.11** |
| Operating system | **Linux** |
| Region | **Central India** |
| Pricing plan | **Basic B1** (check the summary says about ₹1,093/month) |
| Monitoring → Application Insights | **No** |
| Deployment → Continuous deployment | off (we upload a zip) |

"Secure unique default hostname" adds random characters to the address: use the **Default domain** from the app's Overview page.

### 3. Settings
**Settings → Configuration → General settings**:
- **Startup command:** `python -m uvicorn main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips "*"`
- **Always on:** On · **HTTPS only:** On · **Session affinity:** Off
- **SCM / FTP Basic Auth Publishing Credentials:** Off (the upload below signs in with your Microsoft account) · **FTP state:** Disabled · **Remote debugging:** Off
- Leave the rest as it is, and **Save**.

**Settings → Environment variables → App settings**, then **Apply**:

| Name | Value |
|---|---|
| `SCM_DO_BUILD_DURING_DEPLOYMENT` | `true` (Azure installs `requirements.txt` from the zip) |
| `WEBSITES_PORT` | `8000` |
| `DATABASE_URL` | `sqlite:///./missing_piece.db` |
| `APP_URL` | the Vercel URL, e.g. `https://missing-piece-rho.vercel.app` (customer links open here) |
| `CORS_ORIGINS` | the same Vercel URL (https, no trailing slash) |
| `DEMO_MODE` | `true` |
| `DEMO_ADMIN_TOKEN` | a long random string, kept by the presenter |
| `DEMO_AUTO_RESET_MINUTES` | `30` |
| `STORE_TZ` | `Asia/Kolkata` |
| `LLM_ENABLED` | `true` |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` |
| `GEMINI_API_KEY`, `SARVAM_API_KEY` | from `backend/.env` |
| `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` | **test** keys only |
| `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` | a fixed pair, or every restart makes new keys and old phone subscriptions stop working |
| `VAPID_SUBJECT` | `mailto:service@example.com` |

Don't set `REDIS_URL`.

### 4. Upload the code
The backend lives in `backend/`, and Azure expects the app at the top of the upload, so we upload a zip of just that folder. Build it from git, which leaves out `backend/.env` (local keys and a local Redis address) and the `.db` files:

```powershell
git archive --format=zip -o backend.zip HEAD:backend   # run in the repo folder
```

It packs the **last commit**, so commit first. Then in the portal open **Cloud Shell** (the `>_` icon) → **Bash** → *No storage account required* → **Manage files → Upload** → `backend.zip`, and run:

```
az webapp deploy --resource-group missing-piece_group --name missing-piece --src-path backend.zip --type zip
```

The build takes about 10 minutes on B1 (OR-Tools and the Google packages are large). **The command often stops with `504 GatewayTimeout` before that: the build carries on.** Follow it with:

```
az webapp log deployment show -n missing-piece -g missing-piece_group
```

It is done at *Deployment successful*. Don't start a second upload while one is building. (Kudu's `/ZipDeployUI` drag-and-drop page only exists on Windows apps, so it isn't used here.)

### 5. Check it
1. `https://<default-domain>/health` answers `{"status":"ok","service":"missing-piece"}` about a minute after the build. Then open `/docs`.
2. `https://<default-domain>/demo/preflight` answers `"ok": true` with `app_url` set to the Vercel URL.
3. If it doesn't start: portal → app → **Monitoring → Log stream**, or `az webapp log tail -n missing-piece -g missing-piece_group` in Cloud Shell.

### 6. Frontend on Vercel
1. Vercel → **Add New → Project** → import the repo:
   - **Root Directory:** `frontend`
   - **Framework preset:** Vite (build `npm run build`, output `dist`)
2. Set `VITE_API_URL` = `https://<default-domain>` (no trailing slash). Vercel warns that `VITE_` values reach the browser: that's expected, the API address isn't a secret. It is read at build time, so **redeploy** after changing it.
3. Use the main address (`missing-piece-rho.vercel.app`), not the per-deploy ones: `CORS_ORIGINS` allows only the address it names.

### 7. Deploying new code
- **Frontend:** every push to `main` redeploys Vercel.
- **Backend:** commit and push, rebuild the zip (step 4), upload it in Cloud Shell and run `az webapp deploy` again. The demo goes back to the morning.

### 8. Before judging
1. Open the presenter link `https://missing-piece-rho.vercel.app/?presenter=<token>#/live` once in the presenting browser, then press **Reset demo data**.
2. Run **Watch the automation** end to end.
3. Open a customer link on a real phone to check that links, notifications and offline mode work over HTTPS.

## If something goes wrong

| Symptom | Fix |
|---|---|
| `az webapp deploy` ends with `504 GatewayTimeout` | Not a failure: the build is still running. Check `az webapp log deployment show`, and wait for *Deployment successful* |
| `/health` shows **503** | The build or start-up isn't finished; wait a minute. If it stays, check the Log stream: usually the startup command or `WEBSITES_PORT` |
| The screens say *You're offline* | Open `/health` on the Azure address. Check `VITE_API_URL` on Vercel is that address and the frontend was redeployed |
| "Failed to fetch" / CORS error in the console | `CORS_ORIGINS` must match the Vercel URL exactly (https, no trailing slash). Saving an app setting restarts the app |
| Customer links open `localhost` | Set `APP_URL` to the Vercel URL |
| A demo button says *Demo controls need the presenter link* | Open the presenter link once in that browser |
| *A presentation is running* banner | Someone is running the walkthrough; it lifts when they stop, or 2 minutes after their tab closes |
| The demo went back to the morning by itself | Auto reset ran after 30 idle minutes, or the app restarted after a deploy or a settings change. Expected |
| The note reader always says *AI took longer than 3s* | Gemini is slow or over its free quota: the keyword rules answer. See `GEMINI_MODEL` in [07 · Setup](07-setup-and-runbook.md) |

## Fallback: Render's free plan (not recommended for a live demo)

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
