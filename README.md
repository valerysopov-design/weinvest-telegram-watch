# telegram-watch

Watches public Telegram channels (via `https://t.me/s/<channel>`) every 10 minutes
and starts the Claude scheduled task **"כתבות מערוצי טלגרם"** once per run with all new posts.
The scheduled task decides which posts are economic news worth an article and publishes them.

## Setup (once)
1. claude.ai/code/routines → open "כתבות מערוצי טלגרם" → **Add another trigger** → **API** → copy the URL → **Generate token** (shown once).
2. GitHub repo → Settings → Secrets and variables → Actions → New repository secret:
   - `ROUTINE_FIRE_URL` = the URL
   - `ROUTINE_FIRE_TOKEN` = the token
3. Actions → telegram-watch → **Run workflow** once. The first run only records the current
   last post of every channel (nothing is sent). From then on only new posts are sent.

Tip: tick "Dry run" in **Run workflow** to see what would be sent without starting the task.

## Adding a channel
Add a line to `channels.json`:
```json
{ "username": "ChannelName", "name": "שם הערוץ", "enabled": true }
```
Add `"keywords": "economy"` for channels that are mostly not about the economy: only posts
containing a word from `economy_keywords` will be sent.
Only **public** channels (with a @username) work. Private channels / numeric ids need a different method.

## Minutes
Every 10 minutes ≈ 100 runs a day. In a **public** repo GitHub Actions minutes are free and unlimited;
in a private repo this exceeds the free 2,000 minutes a month — change the cron to `*/20` there.
No secrets are stored in the code (they live in Actions secrets).
