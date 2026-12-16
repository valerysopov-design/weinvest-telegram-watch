#!/usr/bin/env python3
"""Telegram channel watcher for weinvest.co.il.

Reads the public web preview (https://t.me/s/<channel>) of every channel in
channels.json, finds posts newer than the last one seen (state/last_seen.json)
and adds them to queue/pending.json (kept for 24 hours). The Claude scheduled task
reads that file every 30 minutes and decides which posts are worth an article.

Env:
  DRY_RUN=1           print the queue, do not save anything
"""
import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "state" / "last_seen.json"
QUEUE = ROOT / "queue" / "pending.json"
QUEUE_KEEP_HOURS = 24
IL = ZoneInfo("Asia/Jerusalem")
UA = "Mozilla/5.0 (X11; Linux x86_64) weinvest-telegram-watch"
MAX_POST_CHARS = 3000          # per post, in the queue
MAX_POST_AGE_HOURS = 24        # never send posts older than this (e.g. after a long outage)
DRY_RUN = os.environ.get("DRY_RUN") == "1"


def fetch(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "he,en"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            print(f"  fetch failed ({i + 1}/{tries}): {url}: {e}", file=sys.stderr)
            time.sleep(5 * (i + 1))
    return None


def to_text(fragment):
    s = re.sub(r"<br\s*/?>", "\n", fragment)
    s = re.sub(r"<a [^>]*href=\"([^\"]+)\"[^>]*>(.*?)</a>", lambda m: f"{m.group(2)} ({m.group(1)})", s, flags=re.S)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n\n", s).strip()


def parse_posts(page, username):
    """Return [{id, url, time_il, text}] from a t.me/s page, oldest first."""
    posts = []
    for block in page.split('data-post="')[1:]:
        ref = block.split('"', 1)[0]                     # e.g. MOF_Israel/1234
        if "/" not in ref or ref.split("/")[0].lower() != username.lower():
            continue
        try:
            pid = int(ref.split("/")[1])
        except ValueError:
            continue
        t = re.search(r'<time datetime="([^"]+)"', block)
        when = dt.datetime.fromisoformat(t.group(1)).astimezone(IL) if t else None
        m = re.search(r'class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', block, re.S)
        text = to_text(m.group(1)) if m else ""
        if not text:
            if "tgme_widget_message_document" in block:
                text = "[מסמך מצורף ללא טקסט]"
            elif "tgme_widget_message_photo" in block or "tgme_widget_message_video" in block:
                text = "[תמונה/וידאו ללא טקסט]"
        posts.append({"id": pid, "url": f"https://t.me/{ref}", "time_il": when, "text": text})
    posts.sort(key=lambda p: p["id"])
    return posts


def main():
    cfg = json.loads((ROOT / "channels.json").read_text(encoding="utf-8"))
    econ = cfg.get("economy_keywords", [])
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    now = dt.datetime.now(IL)
    new_items, changed = [], False

    for ch in cfg["channels"]:
        if not ch.get("enabled", True):
            continue
        user = ch["username"]
        page = fetch(f"https://t.me/s/{user}")
        if page is None:
            print(f"{user}: unreachable, skipped")
            continue
        posts = parse_posts(page, user)
        if not posts:
            print(f"{user}: no posts parsed (channel private or page changed?)")
            continue
        last = state.get(user)
        newest = posts[-1]["id"]
        if last is None:
            # First time we see this channel: remember where we are, send nothing.
            state[user] = newest
            changed = True
            print(f"{user}: first run, baseline set to {newest}")
            continue
        fresh = [p for p in posts if p["id"] > last]
        if newest > last:
            state[user] = newest
            changed = True
        kw = econ if ch.get("keywords") == "economy" else ch.get("keywords") or None
        kept = 0
        for p in fresh:
            if p["time_il"] and (now - p["time_il"]).total_seconds() > MAX_POST_AGE_HOURS * 3600:
                continue
            if kw and not any(k in p["text"] for k in kw):
                continue
            new_items.append((ch, p))
            kept += 1
        print(f"{user}: last={last} newest={newest} new={len(fresh)} sent={kept}")

    if new_items:
        queue = json.loads(QUEUE.read_text(encoding="utf-8")) if QUEUE.exists() else []
        known = {q["key"] for q in queue}
        for ch, p in new_items:
            key = f"tg-{ch['username']}-{p['id']}"
            if key in known:
                continue
            body = p["text"][:MAX_POST_CHARS] + ("…" if len(p["text"]) > MAX_POST_CHARS else "")
            queue.append({
                "key": key,
                "channel": ch["username"],
                "channel_name": ch["name"],
                "post_time": p["time_il"].isoformat(timespec="minutes") if p["time_il"] else None,
                "added_at": now.isoformat(timespec="minutes"),
                "url": p["url"],
                "text": body,
            })
        changed = True
        print(f"queued {len(new_items)} post(s)")
    else:
        queue = json.loads(QUEUE.read_text(encoding="utf-8")) if QUEUE.exists() else None

    if queue is not None:
        # Keep only the last QUEUE_KEEP_HOURS hours.
        cutoff = now - dt.timedelta(hours=QUEUE_KEEP_HOURS)
        kept = [q for q in queue if dt.datetime.fromisoformat(q["added_at"]) >= cutoff]
        if len(kept) != len(queue):
            changed = True
        queue = kept

    if DRY_RUN:
        print("---- DRY RUN, queue would be: ----")
        print(json.dumps(queue, ensure_ascii=False, indent=2))
        return 0

    if changed:
        STATE.parent.mkdir(exist_ok=True)
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        if queue is not None:
            QUEUE.parent.mkdir(exist_ok=True)
            QUEUE.write_text(json.dumps(queue, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0

if __name__ == "__main__":
    sys.exit(main())
