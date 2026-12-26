#!/usr/bin/env python3
"""Artispreneur LinkedIn nightly poster.

Runs nightly (GitHub Actions cron). Each run:
1. Makes sure a post exists in the queue for tomorrow (drafts one via free
   OpenRouter models from the theme rotation + that day's music news if the
   queue ran dry).
2. Schedules the earliest unscheduled queued post via the Buffer GraphQL API
   for 8:00 AM Central on its date.
3. If Buffer fails, leaves the block unmarked so the 10 AM browser fallback
   poster can ship it.

Queue file: queue/week1.md. Blocks look like:
  ## DAY 2 - Thu Dec 10 - The Directory[ - SCHEDULED <iso> bufferPostId=<id> | - POSTED <date> <url>]
"""

import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

CT = ZoneInfo("America/Chicago")
BUFFER_URL = "https://api.buffer.com/graphql"
LINKEDIN_CHANNEL_ID = "674824ad9be8e4e2b7d87b86"
QUEUE_PATH = "queue/week1.md"

BUFFER_TOKEN = os.environ.get("BUFFER_TOKEN", "").strip()
OPENROUTER_KEY = os.environ.get("OPENROUTER_KEY", "").strip()

FREE_MODELS = [
    "google/gemma-4-31b-it:free",
    "google/gemma-4-26b-a4b-it:free",
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "meta/muse-ember-1.1:free",
    "liquid/lfm-3-1.7b:free",
]

TAGLINES = [
    "Art means business",
    "your AI artist manager",
    "your one stop shop for artist development",
    "Every artist is an entrepreneur",
]

# Weekday -> theme (Mon=0 .. Sun=6), matching the week-1 rotation.
THEMES = {
    0: ("The daily brief", "five minutes every morning: the music-business news that affects your income"),
    1: ("Your name, your site, your money", "your own artist site: your music, your EPK, your booking info, one address you own"),
    2: ("Your AI artist manager", "it plans your next moves, drafts your outreach, builds your EPK, keeps your business in one place"),
    3: ("The Directory", "50,000+ industry contacts: venues, press, playlist curators, music supervisors, radio"),
    4: ("Your EPK, done right", "an EPK that gets replies: your story, your best tracks, your photos, your press, one clean page"),
    5: ("Get it in writing", "generate a real contract before you play: the date, the fee, the terms, both signatures"),
    6: ("Learn the business", "the Academy: courses and tutorials built for working musicians - royalties, publishing, booking, sync, taxes"),
}

HEADING_RE = re.compile(r"^## DAY (\d+) - ([^-]+?) - (.+?)(?: - (POSTED|SCHEDULED) (.*))?$")


def http_json(url, payload, token):
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + token},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def parse_blocks(text):
    """Return list of dicts: {num, datestr, title, status, status_extra, start, end} and the header."""
    lines = text.splitlines()
    header_end = 0
    for i, ln in enumerate(lines):
        if ln.startswith("## DAY"):
            header_end = i
            break
    blocks = []
    idxs = [i for i, ln in enumerate(lines) if ln.startswith("## DAY")]
    for j, start in enumerate(idxs):
        end = idxs[j + 1] if j + 1 < len(idxs) else len(lines)
        m = HEADING_RE.match(lines[start].strip())
        if not m:
            continue
        blocks.append({
            "num": int(m.group(1)),
            "datestr": m.group(2).strip(),
            "title": m.group(3).strip(),
            "status": m.group(4),
            "status_extra": (m.group(5) or "").strip(),
            "start": start,
            "end": end,
            "body": "\n".join(lines[start + 1:end]).strip(),
        })
    return lines, blocks


def block_date(block, today):
    """Parse 'Thu Dec 10' into a date, picking the nearest sensible year."""
    m = re.search(r"([A-Z][a-z]{2}) (\d{1,2})", block["datestr"])
    if not m:
        return None
    mon = datetime.strptime(m.group(1), "%b").month
    day = int(m.group(2))
    year = today.year
    d = datetime(year, mon, day).date()
    if (d - today.date()).days < -200:
        d = datetime(year + 1, mon, day).date()
    return d


def fetch_news_headlines():
    url = "https://news.google.com/rss/search?q=music%20industry&hl=en-US&gl=US&ceid=US:en"
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            root = ET.fromstring(r.read())
        return [it.findtext("title", "") for it in root.iter("item")][:5]
    except Exception as e:
        print("news fetch failed:", e)
        return []


def draft_post(day_date):
    if not OPENROUTER_KEY:
        print("no OpenRouter key")
        return None
    theme, theme_desc = THEMES[day_date.weekday()]
    news = "\n".join("- " + h for h in fetch_news_headlines()) or "(no headlines today)"
    tagline = TAGLINES[day_date.weekday() % len(TAGLINES)]
    prompt = f"""Write one LinkedIn post for Artispreneur, a platform for working musicians.

Rules, all mandatory:
- Artist-facing, plain artist words. Audience: serious working musicians.
- Theme: {theme} - {theme_desc}.
- No founder backstory. No tech vocab (never say agents, skills, harness, AI models; "playbooks" is fine). No prices.
- 80 to 140 words. Short paragraphs. Punchy opening line about a real artist pain.
- If one of today's music news headlines below fits naturally, open with it; otherwise skip news entirely.
- End the post with this tagline idea woven in: "{tagline}".
- The very last line must be exactly: artispreneur.com
- Output only the post text, nothing else.

Today's music news headlines:
{news}"""
    for model in FREE_MODELS:
        try:
            r = http_json(
                "https://openrouter.ai/api/v1/chat/completions",
                {"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 500},
                OPENROUTER_KEY,
            )
            text = (r["choices"][0]["message"]["content"] or "").strip().strip('"')
            if "artispreneur.com" in text and 300 < len(text) < 1500:
                # force the last line rule
                text = re.sub(r"\n*artispreneur\.com\s*$", "", text).rstrip() + "\n\nartispreneur.com"
                print("drafted with", model)
                return text
            print("draft rejected from", model, "- bad shape")
        except Exception as e:
            print("model failed:", model, str(e)[:120])
    return None


def schedule_with_buffer(text, due_dt):
    due_iso = due_dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    mutation = """
    mutation($input: CreatePostInput!) {
      createPost(input: $input) {
        __typename
        ... on PostActionSuccess { post { id dueAt } }
        ... on LimitReachedError { message }
        ... on InvalidInputError { message }
        ... on UnauthorizedError { message }
        ... on UnexpectedError { message }
        ... on RestProxyError { message }
      }
    }"""
    variables = {"input": {
        "channelId": LINKEDIN_CHANNEL_ID,
        "text": text,
        "mode": "customScheduled",
        "schedulingType": "automatic",
        "dueAt": due_iso,
        "needsApproval": False,
        "assets": [],
    }}
    r = http_json(BUFFER_URL, {"query": mutation, "variables": variables}, BUFFER_TOKEN)
    if r.get("errors"):
        raise RuntimeError("graphql errors: " + json.dumps(r["errors"])[:300])
    payload = r["data"]["createPost"]
    if payload["__typename"] != "PostActionSuccess":
        raise RuntimeError(payload["__typename"] + ": " + payload.get("message", ""))
    return payload["post"]


def main():
    today = datetime.now(CT)
    tomorrow = (today + timedelta(days=1)).date()
    with open(QUEUE_PATH) as f:
        text = f.read()
    lines, blocks = parse_blocks(text)

    # Never queue two posts for one day: stop if tomorrow is already covered.
    for b in blocks:
        m = re.match(r"(\d{4}-\d{2}-\d{2})", b["status_extra"]) if b["status"] == "SCHEDULED" else None
        if m and m.group(1) >= tomorrow.isoformat():
            print("already scheduled for %s; nothing to do" % m.group(1))
            return 0

    # 1. Make sure there is an unposted block for tomorrow (or later).
    future_unposted = [
        b for b in blocks
        if not b["status"] and block_date(b, today) and block_date(b, today) >= tomorrow
    ]
    if not future_unposted:
        print("queue dry for tomorrow; drafting a new post")
        body = draft_post(datetime.combine(tomorrow, datetime.min.time()))
        if not body:
            print("DRAFT FAILED - no new post added; existing queue untouched")
        else:
            day_num = max([b["num"] for b in blocks] or [0]) + 1
            heading = "## DAY %d - %s - %s" % (
                day_num,
                tomorrow.strftime("%a %b ") + str(tomorrow.day),
                THEMES[tomorrow.weekday()][0],
            )
            with open(QUEUE_PATH, "a") as f:
                f.write("\n\n" + heading + "\n" + body + "\n")
            with open(QUEUE_PATH) as f:
                text = f.read()
            lines, blocks = parse_blocks(text)
            print("appended:", heading)

    # 2. Schedule the earliest unmarked block.
    pending = [b for b in blocks if not b["status"]]
    if not pending:
        print("nothing pending; all queued posts are scheduled or posted")
        return 0
    block = pending[0]
    d = block_date(block, today) or tomorrow
    run_date = max(d, tomorrow)
    due_dt = datetime(run_date.year, run_date.month, run_date.day, 8, 0, tzinfo=CT).astimezone(ZoneInfo("UTC"))

    if not BUFFER_TOKEN:
        print("BUFFER FAILED - no token; leaving block for the browser fallback")
        return 2
    try:
        post = schedule_with_buffer(block["body"], due_dt)
    except Exception as e:
        print("BUFFER FAILED:", str(e)[:300])
        print("leaving DAY %d unmarked for the 10 AM browser fallback" % block["num"])
        return 2

    # 3. Mark the block scheduled.
    marker = " - SCHEDULED %s bufferPostId=%s" % (due_dt.strftime("%Y-%m-%dT%H:%MZ"), post["id"])
    lines[block["start"]] = lines[block["start"]] + marker
    with open(QUEUE_PATH, "w") as f:
        f.write("\n".join(lines) + "\n")
    print("SCHEDULED DAY %d for %s, buffer post %s" % (block["num"], due_dt.isoformat(), post["id"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
