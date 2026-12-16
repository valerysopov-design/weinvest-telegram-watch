#!/usr/bin/env python3
"""Telegram channel watcher for weinvest.co.il.

Reads the public web preview (https://t.me/s/<channel>) of every channel in
channels.json, finds posts newer than the last one seen (state/last_seen.json)
and, if there are any, fires the Claude scheduled task ONCE with all new posts
in the request text. The scheduled task decides which posts are worth an article.

Env:
  ROUTINE_FIRE_URL    full fire URL of the scheduled task (.../routines/trig_.../fire)
  ROUTINE_FIRE_TOKEN  its bearer token (sk-ant-oat01-...)
  DRY_RUN=1           print what would be sent, do not fire and do not save state
"""
import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "state" / "last_seen.json"
IL = ZoneInfo("Asia/Jerusalem")
UA = "Mozilla/5.0 (X11; Linux x86_64) weinvest-telegram-watch"
MAX_POST_CHARS = 3000          # per post, in the text sent to the task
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
        lines = [
            f"פוסטים חדשים מערוצי טלגרם ממשלתיים/מקצועיים ({now:%d.%m.%Y %H:%M} שעון ישראל).",
            f"סה\"כ {len(new_items)} פוסטים. לכל פוסט: ערוץ, מזהה (לשדה story_key), זמן, קישור וטקסט.",
            "",
        ]
        for ch, p in new_items:
            body = p["text"][:MAX_POST_CHARS] + ("…" if len(p["text"]) > MAX_POST_CHARS else "")
            when = p["time_il"].strftime("%d.%m.%Y %H:%M") if p["time_il"] else "?"
            lines += [
                "=====",
                f"ערוץ: {ch['name']} (@{ch['username']})",
                f"מזהה: tg-{ch['username']}-{p['id']}",
                f"זמן: {when}",
                f"קישור: {p['url']}",
                "טקסט:",
                body,
                "",
            ]
        text = "\n".join(lines)[:60000]
        if DRY_RUN:
            print("---- DRY RUN, would send: ----\n" + text)
            return 0
        if not fire(text):
            # Do not save state, so the same posts are sent again next run.
            return 1

    if changed and not DRY_RUN:
        STATE.parent.mkdir(exist_ok=True)
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


def fire(text):
    url, token = os.environ.get("ROUTINE_FIRE_URL"), os.environ.get("ROUTINE_FIRE_TOKEN")
    if not url or not token:
        print("ROUTINE_FIRE_URL / ROUTINE_FIRE_TOKEN missing", file=sys.stderr)
        return False
    body = json.dumps({"text": text}).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": f"Bearer {token}",
        "anthropic-version": "2026-10-21",
        "anthropic-beta": "experimental-cc-routine-2026-04-01",
        "Content-Type": "application/json",
    })
    # No retry on errors after the request may have reached the server: the endpoint
    # has no idempotency key and a retry could start a second run. Retry only 429/503.
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                print("fired:", r.read().decode()[:300])
                return True
        except urllib.error.HTTPError as e:
            msg = e.read().decode()[:300]
            print(f"fire HTTP {e.code}: {msg}", file=sys.stderr)
            if e.code in (429, 503) and i < 2:
                time.sleep(int(e.headers.get("Retry-After", "30")))
                continue
            return False
        except Exception as e:  # noqa: BLE001
            print(f"fire failed: {e}", file=sys.stderr)
            return False
    return False


if __name__ == "__main__":
    sys.exit(main())
