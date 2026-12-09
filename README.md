# Artispreneur LinkedIn poster

Always-on LinkedIn poster for the Artispreneur company page.

- Nightly GitHub Actions cron (10:15 PM CT) runs `poster.py`:
  1. If the queue has no unposted post for tomorrow, drafts one with free OpenRouter models from the theme rotation + that day's music-industry headlines, and appends it to the queue.
  2. Schedules the earliest unscheduled queued post via the Buffer GraphQL API for 8:00 AM CT.
  3. If Buffer fails, the block stays unmarked and the run fails loudly: the 10 AM browser fallback poster owns that day's post.
- Queue: `queue/week1.md` (rolling). A block is done when its heading ends in `- SCHEDULED ... bufferPostId=...` or `- POSTED ...`.
- Free only: GitHub Actions free tier, OpenRouter `:free` models, Buffer free plan (one scheduled post at a time, well under the 10-post cap).

## For the 10 AM browser fallback poster

Pull this repo's `queue/week1.md` before posting. Skip any block marked SCHEDULED or POSTED. After shipping one by browser, mark it `- POSTED <date> <linkedin url>` so nobody double-posts.

## Content rules (from the week-1 brief)

Artist-facing, plain artist words, platform value only. No founder backstory, no tech vocab ("playbooks", never "agents/skills/harness"), no prices. Every post ends with artispreneur.com.
