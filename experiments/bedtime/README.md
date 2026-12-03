# Bedtime vs. socialising

Testing a hunch: socialising late in the day keeps me up later. This is a
deliberately rough experiment, separate from the app -- nothing in `src/minmax`
depends on it, and deleting this directory (plus `tests/test_bedtime.py` and the
`pythonpath` line in `pyproject.toml`) removes it.

## Run it

```sh
uv run python experiments/bedtime/bedtime.py --home ~/.minmax
```

This reads the `timecard` stream, writes `<home>/bedtime.html` and opens it in
your browser. The page is a snapshot: run again after importing more data.

Pass `--home` explicitly for real data. The project's `.envrc` points
`$MINMAX_HOME` at `~/.minmax-dev`, which is what you get without it.

| Option | Default | |
|---|---|---|
| `--home DIR` | `$MINMAX_HOME` | data directory to read |
| `--out FILE` | `<home>/bedtime.html` | where to write the page |
| `--sleep CAT` | `sleep/night` | category (with subcategories) for a night's sleep |
| `--social CAT` | `social` | category (with subcategories) for socialising |
| `--stream KEY` | `timecard` | interval stream to read |
| `--no-open` | | write the page only |

The page holds your data inside it and makes no network requests.

## The page

Last social and bedtime are times of day (later is higher; 25:00 is 1am).
**In between** is the hours from last social to bedtime; being a length rather
than a time, it has its own panel and scale underneath, on the same dates.
**Together** overlays the two times of day, **Stacked** gives every series its own
panel. The checkboxes hide any of the three. Scroll to zoom,
drag to pan, double-click for everything; the 30/90/365-day buttons jump to the
latest data. The table lists the days currently in view, sorts by any column
(try *Bedtime* or *In between*), and clicking a day in either place highlights it
in both. A missing value is a gap, not a zero.

## What counts

- **Perceived day.** A day ends when you sleep, not at midnight.
- **Night.** `sleep/night` runs less than 3 h apart are one night, so waking at
  3am does not create a second bedtime. A night belongs to the date 12 h before
  it starts (a bedtime from noon to the next noon counts for that day). Of two
  separate nights on one day, the longer wins.
- **Bedtime.** When the night starts -- as tracked, so it is when the
  `sleep/night` timer started.
- **Last social.** When the day's last social run *ended*. A run belongs to the
  day whose waking hours it *started* in: after the previous night's wake-up,
  before the next bedtime. If either night is untracked, the day rolls over at
  05:00 instead.
- Times use the UTC offset recorded with each run, so travel and daylight saving
  read as the local clock did.

## Reading it

You cannot socialise after going to bed, so last-social is always earlier than
bedtime, and a night that runs late for *any* reason leaves more room for late
socialising. The two moving together is therefore expected even if socialising
has no effect. Testing the hunch properly needs something that separates the two,
for example comparing bedtimes after days with and without plans that were fixed
in advance.
