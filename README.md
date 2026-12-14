<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:5421d53a5348309f21bfab8402d7c4b87c82a538bd4177e3c142bca366f0c6c3 -->

# MEGA Unified Bot

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:bdf042eb9e712f860e44c51b551feb8670b738c82fd3f0818af3111455a20396 -->

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:3bf81892790d49e85e7b801dec5cfd9cd9882002490cb137b00120b9ececf85e -->

One Telegram bot for bulk renaming and for managing multiple MEGA accounts. The owner and approved users can manage their own accounts and files in a private chat.

<!-- /coderabbit-ai-generated:v1 -->

**New: saved Manager account credentials**

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:e2cad972eba66c1dbf2132c102054c36f0a8971831cc3b62294761d56a834076 -->

- In your private bot chat, send `/credentials` and select one of your managed accounts to view its saved MEGA email and password. Each approved user's accounts, credentials, settings and pending jobs are isolated; existing owner data stays with the owner.

<!-- /coderabbit-ai-generated:v1 -->
- To save a password for an existing managed account, use `/savecredentials email password`. The password is not verified by this command. Previously unsaved passwords cannot be recovered.
- Manager credentials are encrypted using `SESSION_SECRET`. Keep the same secret and MongoDB volume when deploying updates. The normal Renamer `/login` does not save passwords.
- Deploy this branch to your server before using these commands. Telegram bot chats are not end-to-end encrypted; delete the revealed message after copying it.

<!-- /coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:82d7a5db9e96cec516ac18792629051bda57b535d5da22cb9a8d19bb4e1afda1 -->

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:4469d33698481f8f348a05874cc73cc104d44e4ea23419ed0e463ee7f84c740e -->

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:dbe6706e02fad0bacaf5cb5f32317b5cc01dbc40cd4c7493b0a796bf8a578f98 -->

- Send `/manager` to open the account and folder menu. Add an account with `/addaccount email password [2fa]`, then use `/accounts` to select it.

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:a7ff6f388c0a525fde2da47da6428d8388c6ad670878ed2e895408aaa561ae63 -->

### Optional AI assistant

The optional assistant interprets written Hindi, Hinglish and English requests for existing bot actions, including accounts, folders, files, inbox, promo, settings, jobs and owner controls. Existing commands and buttons remain available whether AI is on or off. Each authorized user opts in privately with `/assistant on`; `/assistant off` stops AI and `/assistant cancel` clears an unfinished clarification. `/assistant` shows its status. The same private-chat and owner-only permissions apply to AI actions. Login and credential entry use the existing private commands; do not send passwords or API keys as plain text.

<!-- /coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:79e4e0176089b590f01cd62f654523d189ba534f57dee140a2a147c2472ee746 -->

1. Create a Gemini API key in [Google AI Studio](https://aistudio.google.com/apikey), choosing a **Free Tier** project without a linked billing account. Add `GEMINI_API_KEY` to the server's `backend/.env` and run `docker compose up -d` to recreate the bot. Gemini is the default provider and `GEMINI_MODEL` defaults to `gemini-3.8-flash`, which has a free tier subject to model, account, region and quota availability. The bot cannot verify your Google project's billing status; a paid project may incur charges. Check the [current pricing](https://ai.google.dev/gemini-api/docs/pricing) and your AI Studio billing tier. Never send the key in Telegram or commit it.

   To use the previous OpenAI integration instead, explicitly set `ASSISTANT_PROVIDER=openai` and `OPENAI_API_KEY` (optional `OPENAI_MODEL`); OpenAI API usage may incur charges. Existing OpenAI keys are ignored by the new default. Each user must send `/assistant on` again after changing providers, so a previous opt-in never sends messages to a different provider.

<!-- /coderabbit-ai-generated:v1 -->
<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:0ed05d6c58eea23f6d77c3429ea764e1e5c7d739262f76e41d6a750c8616d706 -->

2. In the bot's private chat send `/assistant on`. For last-link requests, import a new MEGA folder link successfully; older imports made before the original assistant version cannot be identified automatically.
3. Write a request such as `auto-create on karo`, `accounts dikhao`, `Films folder ka naam Cinema kar do`, or `last link ke folders dikhao`. Generic file and folder actions use the selected active account; requests specifically about the last link use that imported folder. Exact names or relative paths may be needed, especially when items have duplicate names. Last-link rename clarifications expire after ten minutes. A clear single-item rename runs without a separate confirmation and is not covered by `/undo`.
4. Bulk `/rename` and `/undo` retain their preview and confirmation; deleting files, inbox items or accounts retains the existing confirmation. Press a button, or reply directly to the bot's confirmation message with `haan` or `nahi` while AI is on. If a name, action or permission is unclear, no automatic action is guaranteed; use the existing commands or buttons.

<!-- /coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:d1282d7cbac7c808204a023510ec9b94314dd3d4b1e7a3655310565cb8d78d0c -->

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:fac0f62c5cf76da677fe5e2339ec8f8cae8d2091f4c5d1512802c920d4b94bae -->

When enabled, non-command plain-text messages are sent to the selected AI provider, including text ultimately saved to `/inbox`; commands, recognized MEGA links and media are handled separately. Common email, password, OTP and token patterns are intercepted locally, but this filter cannot identify every secret. Never send passwords, API keys or other sensitive data as plain text; use the existing private commands.

<!-- /coderabbit-ai-generated:v1 --> On Google's free tier, Google may use submitted content to improve its products; see [Google's pricing and terms](https://ai.google.dev/gemini-api/docs/pricing). For OpenAI, requests use `store: false` and OpenAI's separate data-handling terms apply. Ordinary text continues to be saved in `/inbox`; its existing auto-upload setting still applies. If quota is exhausted or AI is unavailable, no AI action is performed and the message is saved to the inbox. A failed or uncertain MEGA write is not retried automatically.

<!-- /coderabbit-ai-generated:v1 -->

<!-- /coderabbit-ai-generated:v1 -->
<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:d0c03eb27f0749b768cbe16ccee4fcc552ad3318cb660ee23b6feaadb81da3f4 -->

- Send or forward text, photos or files in your authorized private bot chat. The encrypted inbox is available through `/inbox`: open an item, rename it, download it, upload it to the selected MEGA account and folder, or enable auto-add for future items. Text is saved as a UTF-8 `.txt` file. Telegram hosted Bot API downloads are limited to 20 MB.
- To add a promotional file to future MEGA link imports, open `/inbox`, select the saved item and tap **Promo file chunein**. The bot adds it to a `Promotional` folder inside each imported folder after rename. For an individual file link, the promotional folder is beside the imported file in the selected destination; the file's share link does not include the promotional folder. `/promoname name` changes the folder name; `/promo` shows the setting and `/promo off` disables it. Each approved user has their own setting.
- If the imported destination already contains one matching promotional folder, the bot reuses it and adds the selected file. When several folders have that name, it stops and asks you to inspect the destination. If creation or upload is uncertain, it does not retry automatically; inspect the destination before trying the link again.

<!-- /coderabbit-ai-generated:v1 -->
- `/inboxauto on` saves the current selected account and folder as the destination for future inbox items; `/inboxauto off` stops automatic uploads. A failed or interrupted upload has an uncertain outcome: inspect the MEGA folder before manually unlocking a retry. Existing MEGA link handling and Manager rename prompts take precedence over inbox text. Keep the MongoDB volume and original `SESSION_SECRET` to retain inbox data.

<!-- /coderabbit-ai-generated:v1 -->
- To create a new account for each folder link, set `/prefix`, choose `/jobsettings`, and send `/autocreate on`. <!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:6f3ba52043b60475f7f30b87afa0bbfd7da0634e3df9c1b67b53806d37df998b -->

Each folder link then creates a temporary inbox from [mail.tm](https://mail.tm) and attempts one MEGA signup and verification. The bot copies the folder with the names selected in `/jobsettings`, checks them in the new account, and returns a share link after verification.

<!-- /coderabbit-ai-generated:v1 --> Send `/autocreate off` to restore normal link handling; `/cancelauto` requests cancellation.
<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:a3f3e9c0dec4bb2cabb47c476e14e12d14bdf15fe0c036d0786d3e8db7e55157 -->

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:a6b8b341f8bdacf9e18631569ebd86c5addd11906434b483b580acf7a81b825d -->

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:7be0986588346e1c551b5f8bcddf2f8b3d07b3611c73f20219ef1547ea2e9a41 -->

- Signup attempts are separated by at least two minutes per process; errors stop automatic processing. Up to ten folder messages can wait while a job runs. Folder links are encrypted and saved in MongoDB using `SESSION_SECRET`; retain the original volume and key. In private chat, `/queue` lists pending and uncertain jobs. After a restart, `/queue resume` starts only pending jobs; `/queue discard ID` removes a pending job. A started or failed job may have partially completed: inspect the account and destination, then use `/queue resolve ID` to mark it resolved without retrying it. <!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:827d78307af7cbe35017200f16264f0472eae7dc5916dd3e0c058a3ef0e5ff07 -->

A failure or cancellation stops automatic mode. New folder links are blocked until you explicitly choose `/autocreate on` for new-account jobs or `/autocreate off` for normal saves. Check any uncertain job before resolving it; use `/autocreate on` before resuming pending jobs. Older uncertain jobs also block normal saves until you choose a mode.

<!-- /coderabbit-ai-generated:v1 --> Inbox messages waiting in memory and manual folder jobs are not part of this queue.

<!-- /coderabbit-ai-generated:v1 -->

<!-- /coderabbit-ai-generated:v1 -->
<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:f9a1931715546a8f6ccb411e8e7ac579e5661da06215d02ea446dd8d07d9843d -->

- The generated MEGA email and password are saved encrypted before signup, including for uncertain or failed attempts. The temporary mailbox token is kept only in memory. Temporary inboxes can expire, and account recovery may require the mailbox or 2FA even when the password is saved. mail.tm can access verification emails. MEGA may reject or lock accounts; its terms prohibit multiple free accounts.

<!-- /coderabbit-ai-generated:v1 -->

<!-- /coderabbit-ai-generated:v1 -->

<!-- /coderabbit-ai-generated:v1 -->
- Browse and select a save folder with `/folders`. <!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:601fa53d1af222217e37e2f525e784288c2437102d07955a735196bc78b599b3 -->

Paste a file or folder MEGA link in your private chat to copy it.

<!-- /coderabbit-ai-generated:v1 --> Copied items include a share link when MEGA permits sharing.
- Use `/search name` to find items and `/auto` to choose the account with the most available space for imports. File and folder actions include rename, move, share, and move to Rubbish Bin.
- `/prefix` controls bulk rename. `/saveprefix` controls the prefix of newly imported folders. `/renameactive` bulk renames the selected Manager account; `/rename` still uses the normal Renamer session.
<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:7440a67ab5733e734a774e065af2ba06503d5a1ef706649f14c1d99b706e4270 -->

- To copy a folder into a new account, set `/prefix your prefix`, send `/newjob`, then send one MEGA folder link. Use `/newaccount your@email.com password`, verify the email yourself on MEGA, and send `/verified`. The bot connects that account, copies the folder, adds the prefix, and returns a share link if each step succeeds.
<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:fab7eb891a01122ba32791e47523f1216747f951bb12cb935da5dc997aedd03a -->

- Use `/jobsettings` to switch renaming of the main folder, subfolders and files on or off independently. Settings are saved and apply to the next new folder job; an already started job keeps its original choices. All three start ON. With all OFF, the folder is copied and shared without renaming, and a prefix is not required.
<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:1a4e5f7874f31ab3ff2cf60e22922b96c0cc11c79043ed32822dd7144a166901 -->

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:486a08733bf3d945f35c978310b0a4fe58f05993f434a04539724aaf3dadf5f2 -->

- `/newjob all`, `/newjob files` and `/newjob root` remain available as one-job overrides. They do not change saved switches. `/jobsettings` lets each approved user choose **Prefix + purana naam** or **Sirf prefix** for new folder jobs and the root folder renamed by `/saveprefix`. Existing and new installations now default to **Sirf prefix**; the previous saved name mode is reset until the user chooses a mode again. A new job snapshots its choice; changing the setting affects later jobs. File extensions are kept and files with the same extension may receive the same name. `/rename` and `/renameactive` use `/swap` independently; their previous saved swap mode is also reset once.

<!-- /coderabbit-ai-generated:v1 -->

<!-- /coderabbit-ai-generated:v1 -->

<!-- /coderabbit-ai-generated:v1 -->
<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:d0ab6d7f88a1c2b8e37f6e70ee2fbc5e52469e269ecf5cccc0f5a1711b5dff5e -->

- Manager signup credentials are encrypted before the signup request and remain available in `/credentials` after cancellation or restart. The pending verification state remains in memory for up to 30 minutes; the pending folder job expires after one hour and is lost if the bot restarts. If the account is verified but needs reconnecting before the job expires, use `/addaccount`; `/resumejob` retries the key setup when explicitly requested.

<!-- /coderabbit-ai-generated:v1 -->
- Signup requests are spaced by at least two minutes per process and are not retried automatically. If a request or a folder operation has an uncertain outcome, inspect the email and MEGA account before trying again.

<!-- /coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:fb0aff76f5ab6d0562a0873c7b83278fe8684875c9521f241619100f8132b9d3 -->

Both command sets share one Telegram poller and serialize work on the same MEGA account. Manager credentials and MEGA sessions are encrypted with `SESSION_SECRET` in MongoDB; `/login` for the Renamer alone still does not save passwords. <!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:e3357cfd30cfca3f8898b3a9b50a5841f735c98c69e341976f99ac6d670e36ea -->

Use `/credentials` in your private bot chat to view or delete your saved Manager credentials.

<!-- /coderabbit-ai-generated:v1 --> Telegram bot chats are not end-to-end encrypted and revealed messages remain in chat until deleted. `/savecredentials email password` saves an existing managed account’s password without verifying it; 2FA codes are never saved. Previously unsaved passwords cannot be recovered. Keep the MongoDB volume and original `SESSION_SECRET`; losing either can make credentials inaccessible. Reconnect expired Manager sessions explicitly with `/addaccount`. If a copy fails or the response is uncertain, check the destination before trying again.

<!-- /coderabbit-ai-generated:v1 -->

### Existing data

To retain the Renamer's sessions, settings and jobs, use its existing MongoDB database and `SESSION_SECRET`. The Manager reads its existing account and folder metadata when those collections are in the same database; it does not automatically import from another database or use old stored passwords. Reconnect each account explicitly. Reconnection removes the legacy password field for that account from the database in use.

Based on `mega-renamer-bot` (`f4f490d`) and `Mega_handler` (`c26f3ab`).

<!-- /coderabbit-ai-generated:v1 -->

## How it works
```
You:  /login you@mail.com yourpassword      (only once)
Bot:  ✅ Logged in. Session saved
You:  /prefix @FreeDish1 [TG]
Bot:  ✅ Prefix updated to: @FreeDish1 [TG]
<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:115d68e9c3a9e1c9d4941b98ae7944d68ca8e7d970f54a64661f3541b888acb9 -->

You:  /rename
Bot:  🔎 Rename preview — choose Confirm
Bot:  ⚡ Renaming… ▰▰▰▰▰▰▱▱▱▱▱▱ 50%   (live progress)

<!-- /coderabbit-ai-generated:v1 -->
Bot:  ✅ Renamed 235 items
      🔤 Prefix: @FreeDish1 [TG]
      📂 Folder Rename: 🚫 Disabled
      🔁 Swap Mode: 🚫 Disabled
      ⏱️ 4.99s
```
`Movie.Hindi.720p.mkv` ➜ `@FreeDish1 [TG].mkv`. The old name is removed and the extension is kept.

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:2bc8a2d87cdac01ed1105fc045032fe393e27ab80906c6e755a428856c9cba5e -->

### User commands (authorized users only)
| Command | Effect |
|---|---|
| `/prefix <text>` | Saves your prefix |
| `/login email password [2fa]` | Logs in once and saves an encrypted session. The bot deletes your message right away. |
| `/rename` | Shows a preview; changes start only after confirmation. |
| `/undo` | Previews restoring the latest direct rename; confirmation restores only items still matching the renamed state. |
| `/logout` | Closes the MEGA session and deletes it |
| `/settings` | Settings panel with tap buttons |
| `/folder` | Turns folder renaming on or off |
| `/swap` | Keeps the old name after the prefix (`@FreeDish1 [TG] Movie.mkv`) |
| `/id` | Shows your Telegram ID (works for everyone) |

`/renameactive` also uses preview and undo. Automatic folder imports retain their existing automatic behavior and are not covered by `/undo`. A preview expires after 30 minutes. Preview and undo names are stored encrypted in MongoDB; keep the same volume and `SESSION_SECRET`. Earlier renames made before this feature cannot be undone. Undo skips items that were moved, renamed again, removed, or would conflict with another item. If an operation's result is uncertain, inspect MEGA before requesting undo; no writes are retried automatically.

<!-- /coderabbit-ai-generated:v1 -->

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

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:7fbcad63735ae2f5df211bfe793b10e5e5645956afd0ebd5eaeb7443b17a86a0 -->

## Deploy on a Linux VPS

Use one token from [BotFather](https://t.me/BotFather). Find your own Telegram user ID and set it as `OWNER_ID`. Generate a fresh Fernet key for a new database, or keep your current key if reusing the Renamer database.

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:676bbd2554df3a3f67dc293a625e1ef7e642629c0489e8e4d373754b01049062 -->

```bash
# Only create this file for a new installation; keep your existing file on upgrades.
[ -f backend/.env ] || cp backend/env.example backend/.env
# Set TELEGRAM_BOT_TOKEN, OWNER_ID, DB_NAME and SESSION_SECRET in backend/.env.
docker compose up -d --build
docker compose logs -f bot
```

Compose starts MongoDB, the Telegram bot and dashboard API in one process, and the frontend. Open `http://127.0.0.1:8080` on the server, or use an SSH tunnel such as `ssh -L 8080:127.0.0.1:8080 user@server` and open that address locally. The dashboard and API have no authentication, so the default binding is loopback only. To change the binding or port, set `DASHBOARD_HOST` and `DASHBOARD_PORT` in the shell or a project-root `.env` file used by Compose; expose the dashboard only behind access controls. These are Compose settings, separate from `backend/.env`.

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:58b17b6d7742aab45679c72ff4ead00690972636c1206769006ef5275e18e343 -->

Compose reads `backend/.env` by default; set `BACKEND_ENV_FILE` in the shell or project-root `.env` to use another file. Compose uses its internal MongoDB service regardless of `MONGO_URL` in that file.

<!-- /coderabbit-ai-generated:v1 --> Keep the existing Compose project name, Mongo volume, `DB_NAME` and `SESSION_SECRET` when upgrading. Compose enables one bot poller in the API process, keeps the shared lock mount, and restarts the service if bot startup fails. Stop any old bot process using the same token before starting Compose.

For a standalone installation with a running MongoDB instance:

<!-- /coderabbit-ai-generated:v1 -->

```bash
cd backend
pip install -r requirements-bot.txt
cp env.example .env
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
# Edit .env, including MONGO_URL and SESSION_SECRET, before starting
python -m megabot
```

Stop the old bot processes before starting the combined bot with an existing token.

<!-- /coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:27cd6cb99041a585b4cb1d64590aa79d4ebf79092a6f7d268682a17ee66a39aa -->

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:0f8f9cde969313fbcc650147afcfea5889b450a7ed47da787e9fae2c1a7aa4a4 -->

## Telegram updates

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:77f51b86a9149aa500e51be2dcea9a8df9c91fd4e67927cc447fa8fb63bc1667 -->

The owner can use `/updatesetup` in their private chat for setup instructions and a worker heartbeat check, `/update` to update this checkout and `/updatestatus` to check progress. The bot cannot inspect the host branch directly; the wizard provides commands to check it on the server.

<!-- /coderabbit-ai-generated:v1 --> The host updater uses the current branch's `origin` tracking branch and only applies a fast-forward update. It refuses local tracked or untracked changes, a detached HEAD, an unavailable upstream, or diverged history. Configure non-interactive Git access on the server for private repositories.

One-time setup on a Linux server with a user-level systemd service:

1. Deploy this version first and set `MEGABOT_UPDATER_ENABLED=true` in `backend/.env`. Put Compose interpolation settings such as `BACKEND_ENV_FILE`, `DASHBOARD_HOST`, and `DASHBOARD_PORT` in the project-root `.env` when using them, so the service sees the same settings.
2. Run `docker compose up -d --build` from this checkout, then run `python3 scripts/install_updater.py` as the checkout owner. That user needs access to Docker Compose, the checkout, and Git credentials. Enable lingering for that user if the user service must run without a login session (for example, `sudo loginctl enable-linger USERNAME`).
3. Send `/update` to the bot in the owner's private chat. The bot reports when the host worker finishes. Check `/updatestatus` and the user service logs if it does not report back.

The updater uses the existing Compose project and Mongo volume. It does not mount the Docker socket into the bot. <!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:f730fd6dc6bd0de54052082dc38172047a5de5c60a8b26c3aa372456b4e0735e -->

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:9f65e5facf452249f1e2a5f6493bcb3406882dd389fb80ed33979bec3987653e -->

Updates are refused while a MEGA operation, actively waiting folder message, signup, or folder job is active; new operations are temporarily rejected while an update is in progress. Saved jobs that are paused after a restart or failure stay in MongoDB during an update.

<!-- /coderabbit-ai-generated:v1 -->

<!-- /coderabbit-ai-generated:v1 --> A restart loses in-memory state, so finish or cancel pending work first. <!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:427faa23caa00669c9c0097a6971103026560ed24558371f5fe792d008411a5b -->

If a build or restart fails, the checkout may already contain the new commit and the deployment may be partial. <!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:0e462444671d267996df5ea710df020e0ed9052aedd4ceab566b7cf40a7bf5c1 -->

Operations remain paused until repair is acknowledged. Inspect `docker compose ps` and logs, repair the deployment, then run `python3 scripts/mega_updater.py --ack-repair` on the server before requesting another update.

<!-- /coderabbit-ai-generated:v1 --> The updater never resets local files or automatically retries an uncertain deployment.

<!-- /coderabbit-ai-generated:v1 --> The host service has the checkout owner's Docker and Git permissions.

## Web dashboard

The Compose frontend

<!-- /coderabbit-ai-generated:v1 --> serves the React app and proxies `/api/` to the internal FastAPI service. The API runs the bot and provides `/api/status`, `/api/stats`, `/api/jobs` and `/api/logs`. MongoDB and the API have no host ports; the frontend is the only published service.

For a separate, non-Compose dashboard process, set `RUN_BOT=false` if `python -m megabot` is already running elsewhere. Run only one poller per token.

<!-- /coderabbit-ai-generated:v1 -->

## Deploy guide
1. Create a bot with [@BotFather](https://t.me/BotFather) using `/newbot` and copy the token.
2. Get MongoDB, either a free MongoDB Atlas cluster or the `mongo` service in docker-compose.
3. Deploy `backend/Dockerfile` as a worker on a VPS, Railway, Render or Fly.io. No public port is needed.
4. Set the env vars: `TELEGRAM_BOT_TOKEN`, `OWNER_ID`, `SESSION_SECRET`, `MONGO_URL`, `DB_NAME`.

## Tests
```bash
cd backend && python -m pytest tests/test_megabot.py
```
