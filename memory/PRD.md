# MEGA.nz Bulk Files Renamer Telegram Bot — PRD
## Problem
"Make me a mega.nz bulk files renamer telegram bot repo". Python, all rename modes, per-user MEGA login (existing account, encrypted session in Mongo, no password stored), no preview, bot + web dashboard + README/Dockerfile, very fast.
## Architecture
- backend/megabot: custom async MEGA client (crypto, X-Hashcash PoW, batched parallel renames 250/req x6), renamer rules, Mongo store (Fernet SESSION_SECRET), PTB v21 handlers. Standalone: python -m megabot
- backend/server.py: FastAPI runs bot in lifespan (RUN_BOT) + /api/status, stats, jobs, logs, commands
- frontend: React dark dashboard (status, stats, jobs table, live logs, commands, deploy guide)
## Implemented (Nov 2026)
- Commands: login/logout/me, ls/folders(inline)/cd/refresh, filter, recursive, prefix/suffix/replace/remove/regex/number/case, undo
- Dashboard, README, Dockerfile, docker-compose, tests (iteration_1 passed)
## Not verified
- Real MEGA file listing/rename (no test account); login reaches MEGA auth (-9 on fake creds)
## Backlog
- P1 shared/incoming folders, rename folders option, per-user job history in bot
- P2 dashboard auth, public link support
