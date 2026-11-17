# MEGA.nz Bulk Files Renamer — Telegram Bot

A fast Telegram bot for bulk renaming files in your MEGA.nz cloud. You log in with your existing MEGA account (you don't create a new one). The bot keeps an encrypted session token and never stores your password.

## How it works
```
You:  /prefix @FreeDish1 [TG]
Bot:  ✅ Prefix updated to: @FreeDish1 [TG]
You:  /rename you@mail.com yourpassword
Bot:  ✅ Renamed 235 items
      🔤 Prefix: @FreeDish1 [TG]
      📂 Folder Rename: 🚫 Disabled
      🔁 Swap Mode: 🚫 Disabled
      ⏱️ 4.99s
```

| Command | Effect |
|---|---|
| `/prefix <text>` | Saves your prefix |
| `/rename email password [2fa]` | Logs in once and adds the prefix to every file in your whole Cloud Drive. The bot deletes your message right away. |
| `/folder` | Turns folder renaming on or off |
| `/swap` | Turns swap mode on or off. When on, old leading tags like `@OtherChannel` or `[HD]` are replaced with your prefix. |
| `/settings` | Shows your current settings |

Files that already start with your prefix are skipped. Your email and password are never stored.

**Why it's fast:** it uses its own async MEGA client, sends renames in batches of 250 with 6 batches in parallel, and solves MEGA's login security puzzle automatically.

## Project layout
```
backend/
  megabot/        # the bot (standalone: python -m megabot)
    crypto.py     # MEGA crypto (AES / key derivation / RSA session)
    client.py     # async MEGA API client with batched parallel renames
    store.py      # MongoDB (user settings, jobs, logs)
    bot.py        # Telegram handlers
  server.py       # optional FastAPI dashboard API (also runs the bot)
  Dockerfile
frontend/         # optional React dashboard
docker-compose.yml
```

## Run locally
```bash
cd backend
pip install "python-telegram-bot==21.6" pycryptodome httpx motor cryptography python-dotenv
cp .env.example .env
python -m megabot
```

## Docker
```bash
cp backend/.env.example backend/.env   # edit values
docker compose up -d --build
```

## Web dashboard (optional)
`backend/server.py` runs the bot inside the API process and serves `/api/status`, `/api/stats`, `/api/jobs` and `/api/logs`. The React app in `frontend/` shows that data.
Run **only one** poller per bot token. If you run `python -m megabot` somewhere else, set `RUN_BOT=false` for the dashboard.

## Deploy guide
1. Create a bot with [@BotFather](https://t.me/BotFather) using `/newbot` and copy the token.
2. Get MongoDB, either a free MongoDB Atlas cluster or the `mongo` service in docker-compose.
3. Deploy `backend/Dockerfile` as a worker on a VPS, Railway, Render or Fly.io. No public port is needed.
4. Set the env vars: `TELEGRAM_BOT_TOKEN`, `MONGO_URL`, `DB_NAME`.

## Tests
```bash
cd backend && python -m pytest tests/test_megabot.py
```
