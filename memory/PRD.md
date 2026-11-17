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
## Verified live
- Real user renamed 531/531 items in 9.49s via /rename
## Backlog
- P1 shared/incoming folders, rename folders option, per-user job history in bot
- P2 dashboard auth, public link support

## Update (Nov 2026) — simplified per user
- Bot reduced to: /prefix <text>, /rename email password [2fa] (whole Cloud Drive, credentials never stored), /folder toggle, /swap toggle (replace old @tag/[tag] prefixes), /settings
- Removed sessions/undo/regex/etc. Skips files already prefixed.

## Update 2 (Nov 2026)
- Rename now replaces whole name: Movie.Hindi.720p.mkv -> "<prefix>.mkv"; swap mode keeps old name after prefix
- Owner access control (OWNER_ID=8712354210): /auth, /unauth, /users, /stats, Authorize button on access requests (throttled)
- Account-lock fix: /login once -> Fernet-encrypted session reused by /rename; 120s cooldown after failed login; /logout closes MEGA session
- Live progress bar, /settings inline toggles, per-user lock, generic error handling
- Tests: 48 passing (iteration_3)
