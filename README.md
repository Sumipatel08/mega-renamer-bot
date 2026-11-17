# MEGA.nz Bulk Files Renamer — Telegram Bot

A fast Telegram bot for bulk renaming files in your MEGA.nz cloud. You log in with your existing MEGA account (you don't create a new one). The bot keeps an encrypted session token and never stores your password.

## Why it's fast
- It uses its own small async MEGA API client (`backend/megabot/client.py`) instead of the slow, unmaintained `mega.py` wrapper.
- Renames are packed into **batched API calls** of 250 renames each, with up to 6 batches sent in parallel.
- Your file tree is fetched once and cached for 5 minutes, so renames start right away.
- There's no preview step. The bot renames straight away, and `/undo` reverts the last job.

## Commands
| Command | Example | Effect |
|---|---|---|
| `/login email password [2fa]` | `/login me@x.com hunter2` | Logs in. The bot deletes your message right away. |
| `/ls`, `/folders`, `/cd` | `/cd /Movies/Show` | Lets you move between folders (`/folders` gives tap buttons) |
| `/filter` | `/filter *.mkv` | Only touches files that match the pattern (`off` to reset) |
| `/recursive on` | | Includes files in subfolders |
| `/prefix` | `/prefix [HD] ` | `[HD] file.mkv` |
| `/suffix` | `/suffix _final` | `file_final.mkv` |
| `/replace` | `/replace _ \| .` | Find and replace (`old \| new`) |
| `/remove` | `/remove 1080p` | Removes the text |
| `/regex` | `/regex ^(\d+)\. \| Ep \1 - ` | Python regex substitution |
| `/number` | `/number Episode {n} 1 2` | `Episode 01.mkv`, `Episode 02.mkv`… (sorted in natural order; `{name}` = old name) |
| `/case` | `/case title` | upper / lower / title / sentence |
| `/undo` | | Reverts the last job |
| `/me`, `/refresh` | | Shows account info and settings / reloads the file list |

File extensions are kept for prefix, suffix, case and number.

## Project layout
```
backend/
  megabot/        # the bot (standalone: python -m megabot)
    crypto.py     # MEGA crypto (AES / key derivation / RSA session)
    client.py     # async MEGA API client with batched parallel renames
    renamer.py    # rename rules
    store.py      # MongoDB (sessions encrypted with Fernet, jobs, logs)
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
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"  # -> SESSION_SECRET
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
4. Set the env vars: `TELEGRAM_BOT_TOKEN`, `MONGO_URL`, `DB_NAME`, `SESSION_SECRET`.

## Tests
```bash
cd backend && python -m pytest tests/test_megabot.py
```
