# telegram-watch

Watches public Telegram channels (via `https://t.me/s/<channel>`) every 10 minutes and adds
new posts to `queue/pending.json` (kept for 24 hours).

Two Claude scheduled tasks ("כתבות מערוצי טלגרם") read that file every 30 minutes from
`https://raw.githubusercontent.com/valerysopov-design/weinvest-telegram-watch/main/queue/pending.json`,
decide which posts are economic news worth an article and publish them.
No secrets are needed.

## Adding a channel
Add a line to `channels.json`:
```json
{ "username": "ChannelName", "name": "שם הערוץ", "enabled": true }
```
Add `"keywords": "economy"` for channels that are mostly not about the economy: only posts
containing a word from `economy_keywords` are queued.
Only **public** channels (with a @username) work. Private channels / numeric ids need a different method.
The first run after adding a channel only records its latest post (nothing is queued).

Tip: Actions → telegram-watch → **Run workflow** with "Dry run" shows the queue without saving.

## Minutes
Every 10 minutes ≈ 100 runs a day. GitHub Actions minutes are free and unlimited in a **public** repo
(this one). In a private repo change the cron to `*/20`.
