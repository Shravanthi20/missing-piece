# Missing Piece API on a free Hugging Face Space (Docker, "CPU basic": 2 vCPU, 16 GB RAM).
# The Space needs only this file and README.md: the build pulls the backend from GitHub.
FROM python:3.11.9-slim

RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Spaces run the container as user 1000
RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH \
    PYTHONUNBUFFERED=1

ARG REPO=github.com/Shravanthi20/missing-piece.git
ARG BRANCH=main
WORKDIR /home/user

# A private repo needs a read-only GitHub token in the Space secret GITHUB_TOKEN; a public one doesn't.
# This step is cached: use Settings -> Factory rebuild to pull the latest commit.
RUN --mount=type=secret,id=GITHUB_TOKEN,mode=0444,required=false \
    if [ -s /run/secrets/GITHUB_TOKEN ]; then \
      git clone --depth 1 --branch "$BRANCH" "https://x-access-token:$(cat /run/secrets/GITHUB_TOKEN)@$REPO" app; \
    else \
      git clone --depth 1 --branch "$BRANCH" "https://$REPO" app; \
    fi \
    && git -C app remote set-url origin "https://$REPO" \
    && git -C app log -1 --format='Building commit %h: %s'

WORKDIR /home/user/app/backend
RUN pip install --no-cache-dir --user -r requirements.txt

# Defaults for the hosted demo. Keys and URLs go in the Space's Settings -> Variables and secrets.
ENV DATABASE_URL=sqlite:///./missing_piece.db \
    DEMO_MODE=true \
    DEMO_AUTO_RESET_MINUTES=30 \
    STORE_TZ=Asia/Kolkata \
    LLM_ENABLED=true \
    GEMINI_MODEL=gemini-3.5-flash-lite \
    VAPID_SUBJECT=mailto:service@example.com

EXPOSE 7860
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "7860", "--proxy-headers", "--forwarded-allow-ips", "*"]
