---
title: Missing Piece API
colorFrom: blue
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
---

The Missing Piece backend (FastAPI) for the hosted demo. The web app is on Vercel and calls this Space.

The Dockerfile pulls the code from GitHub (`Shravanthi20/missing-piece`, branch `main`) when it builds.
While the repo is private, the Space secret `GITHUB_TOKEN` (a read-only GitHub token) lets it download the code.
To deploy new code: push to GitHub, then **Settings -> Factory rebuild** here.

Health check: `/health`. API docs: `/docs`.
