# MEGA.nz Bulk Files Renamer — Telegram Bot

A fast Telegram bot for bulk renaming files in your MEGA.nz cloud. You log in with your existing MEGA account (you don't create a new one). The bot keeps an encrypted session token and never stores your password.

## How it works
```
You:  /login you@mail.com yourpassword      (only once)
Bot:  ✅ Logged in. Session saved
You:  /prefix @FreeDish1 [TG]
Bot:  ✅ Prefix updated to: @FreeDish1 [TG]
You:  /rename
Bot:  ⚡ Renaming… ▰▰▰▰▰▰▱▱▱▱▱▱ 50%   (live progress)
Bot:  ✅ Renamed 235 items
      🔤 Prefix: @FreeDish1 [TG]
      📂 Folder Rename: 🚫 Disabled
      🔁 Swap Mode: 🚫 Disabled
      ⏱️ 4.99s
```
`Movie.Hindi.720p.mkv` ➜ `@FreeDish1 [TG].mkv`. The old name is removed and the extension is kept.

### User commands (authorized users only)
| Command | Effect |
|---|---|
| `/prefix <text>` | Saves your prefix |
| `/login email password [2fa]` | Logs in **once** and saves an encrypted session. The bot deletes your message right away. |
| `/rename` | Renames every file in your Cloud Drive using the saved session, with no new login |
| `/logout` | Closes the MEGA session and deletes it |
| `/settings` | Settings panel with tap buttons |
| `/folder` | Turns folder renaming on or off |
| `/swap` | Keeps the old name after the prefix (`@FreeDish1 [TG] Movie.mkv`) |
| `/id` | Shows your Telegram ID (works for everyone) |

### Owner commands (`OWNER_ID` in .env)
| Command | Effect |
|---|---|
| `/auth <user_id>` or reply to a user with `/auth` | Allows a user |
| `/unauth <user_id>` | Removes a user |
| `/users` | Lists allowed users |
| `/stats` | Shows bot statistics |

When an unauthorized user tries the bot, the owner gets an access request with an **✅ Authorize** button.

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:0be0ddd59b264a7385c53f51f77de89686e01bdd49f473eb9c50a25a4368fc89 -->

### MEGA sessions and account locks

Repeated login commands for the same Telegram user and MEGA email reuse the encrypted session. An expired session needs an explicit login. Failed authentication starts a two-minute cooldown for both the Telegram user and the normalized email. Cooldowns are in memory and reset on restart.

Login, rename and logout reject overlapping commands for the same user or email. Renames send at most 150 changes per request, one batch at a time, with a pause between batches. If MEGA signals a rate limit, a block or an uncertain request outcome, the job stops. Inspect the drive before starting another job; earlier writes may have succeeded.

Run one poller per bot token. On a single Linux VPS the standalone worker and dashboard use the same file lock. Containers must mount the same lock directory (as in Compose); isolated hosts or private temporary directories do not coordinate. Set `RUN_BOT=false` for a separate dashboard. Keep the existing Mongo volume, database name and `SESSION_SECRET` across restarts.

Only MEGA can confirm the reason it locked an account. For an incident, record the deployed commit, UTC job/login times, MEGA error codes and the time of the lock notice. Do not share passwords, tokens, session IDs or full request URLs.

<!-- /coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:e7f5d984031328591b09dea8c5c5b556b6b1867c29ce1bdbf40d9530826ef343 -->

## Project layout
```
backend/
  megabot/        # the bot (standalone: python -m megabot)
    crypto.py     # MEGA crypto (AES / key derivation / RSA session)
    client.py     # async MEGA API client with sequential rename batches
    store.py      # MongoDB (user settings, jobs, logs)
    bot.py        # Telegram handlers
  server.py       # optional FastAPI dashboard API (also runs the bot)
  Dockerfile
frontend/         # optional React dashboard
docker-compose.yml
```

<!-- /coderabbit-ai-generated:v1 -->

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
4. Set the env vars: `TELEGRAM_BOT_TOKEN`, `OWNER_ID`, `SESSION_SECRET`, `MONGO_URL`, `DB_NAME`.

## Tests
```bash
cd backend && python -m pytest tests/test_megabot.py
```
