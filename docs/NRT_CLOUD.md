# Cloud live-feed poller

The company live feeds hold current state only, so every missed poll is lost for good. The first
poller ran from a laptop via launchd and only managed **156 of ~805 possible 15-minute polls**
between 3 and 11 December 2026 (19%), because the laptop slept. This job runs the same fetch on
GitHub Actions instead.

## How it works

`.github/workflows/nrt-poll.yml` runs `sos nrt-poll` at :07, :22, :37 and :52 past every hour, then
commits the result to the **`nrt-data`** branch (an orphan branch: no code, only data). `main`
stays clean.

The store (`nrt/` on that branch) is plain CSV:

| File | Contents |
|---|---|
| `polls.csv` | One line per company per poll: time, `ok` or `failed`, rows, new / changed / removed counts, the feed-wide refresh stamp, error text |
| `changes/YYYY/YYYY-MM-DD.csv` | Only the rows that were new, changed or removed at a poll |
| `state.csv` | Latest row of every overflow, used to compare the next poll |

`make nrt-sync` downloads the branch and runs `sos nrt-load`, which rebuilds one row per overflow
per successful poll and appends any polls the warehouse does not already hold. Laptop polls and
cloud polls can sit in `nrt_snapshot` side by side.

## Why a data branch and change-only rows

| Option | Verdict |
|---|---|
| Full snapshot per poll committed to git | ~1,580 rows x 96 polls a day; the repo would grow by hundreds of MB a year |
| Actions artifacts | Deleted after at most 90 days; not a durable record |
| Release assets | Durable, but each poll would need its own asset or a rewrite of one; awkward to append to |
| **Change-only CSV on a data branch** (chosen) | Small, append-only, diffable, durable, free on a public repo |

Measured by replaying the laptop's 156 real polls (246,216 rows) through the store: the store took
**732 KB**, of which about half is the first full snapshot and `state.csv`. Thames had 308 changed
rows and Southern 342 in 8.4 days. The rebuild matched the original **exactly on every column**
except one, described next.

**`last_updated_utc` on Thames** is a feed-wide refresh stamp: every row gets a new value about
every 15 minutes (one value per poll, spread at most 1 s). Storing that as a change would rewrite
all 573 rows each poll. So each poll logs the modal stamp, and rows within 5 s of it are stored as
`~` ("follows the feed stamp"). On rebuild they get the modal stamp, which differed from the
original by at most 1.0 s in the replay (8,072 of 89,388 Thames rows). Southern stamps are
per-overflow and kept exactly.

## Known limits

- **GitHub cron is best-effort.** Scheduled runs often start several minutes late and can be
  skipped when Actions is under load. Each run is logged, so missing slots show up as gaps in
  `polls.csv` rather than silently. The 15-minute interval is not guaranteed.
- **Scheduled workflows on public repos are disabled after 60 days without repository activity.**
  It is not clear from GitHub's docs whether the bot's own commits to `nrt-data` count. If the
  job stops, re-enable it from the Actions tab; a push to `main` resets the clock.
- **A failed feed is logged as `failed`** and its last state is kept; the rebuild produces no rows
  for that company at that poll.
- **Duplicate IDs** (Southern repeats some SWS9xxxx IDs within one poll) are kept apart by a
  `dup` number after sorting; if two duplicates swap content they show as changes.
- Cloning the repo fetches `nrt-data` too. Use `git clone --single-branch` to skip it.

## Running it by hand

Actions tab -> **Live-feed poll** -> **Run workflow**. Tick *dry run* to fetch without committing;
the result is kept as a 7-day artifact. Pull requests that touch the poller also run it as a dry run.
