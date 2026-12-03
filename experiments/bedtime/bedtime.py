"""Does socialising late keep me up? Bedtime and last-social time, per day.

A throwaway-grade experiment, deliberately outside the app: it reads the
timetracking stream from the database, derives two numbers per day, and writes
one self-contained HTML page (``chart.html`` with the data pasted in). Nothing
in ``src/minmax`` knows it exists; delete this directory to remove it.

    uv run python experiments/bedtime/bedtime.py --home ~/.minmax

**Perceived days.** A day ends when you go to sleep, not at midnight. Times are
reported as hours after the *perceived* day's midnight, so going to bed at 1am
on Tuesday is ``25:00`` on Monday.

* A *night* is the ``sleep/night`` runs, with runs less than
  :data:`SAME_NIGHT_GAP` apart joined (waking at 3am does not make a second
  bedtime). It belongs to the date 12 hours before it starts, so a bedtime
  anywhere from noon to the following noon counts for that day. **Bedtime** is
  when it starts. If one day somehow has two separate nights, the one with the
  most sleep in it wins.
* A social run belongs to the day whose waking hours it started in: after the
  previous night's wake-up and before the next night's bedtime. Where either of
  those nights was not tracked, the day rolls over at :data:`FALLBACK_ROLLOVER`
  (05:00) instead. **Last social** is when the day's last social run *ended*.
"""

from __future__ import annotations

import argparse
import json
import sys
import webbrowser
from bisect import bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from minmax.storage.database import default_home, open_database
from minmax.storage.repository import Repository

SAME_NIGHT_GAP = timedelta(hours=3)
FALLBACK_ROLLOVER = timedelta(hours=5)
_NOON = timedelta(hours=12)
_TEMPLATE = Path(__file__).with_name("chart.html")
_PLACEHOLDER = "/*DATA*/null"


@dataclass(frozen=True, slots=True)
class Run:
    """One tracked interval, in local time."""

    start: datetime
    end: datetime
    category: str


@dataclass(frozen=True, slots=True)
class Night:
    day: date
    """The perceived day this night ends."""
    bed: datetime
    wake: datetime


@dataclass(frozen=True, slots=True)
class Day:
    """One perceived day. Hours count from that day's midnight and may pass 24."""

    day: str
    bed: float | None
    social_end: float | None
    social_start: float | None
    social_category: str | None


def nights(sleep: Iterable[Run]) -> list[Night]:
    """Join sleep runs into nights, one per perceived day, in time order."""
    blocks: list[list[Run]] = []
    for run in sorted(sleep, key=lambda r: r.start):
        if blocks and run.start - blocks[-1][-1].end <= SAME_NIGHT_GAP:
            blocks[-1].append(run)
        else:
            blocks.append([run])

    best: dict[date, tuple[timedelta, Night]] = {}
    for block in blocks:
        day = (block[0].start - _NOON).date()
        slept = sum((r.end - r.start for r in block), timedelta())
        if day not in best or slept > best[day][0]:
            best[day] = (slept, Night(day, bed=block[0].start, wake=block[-1].end))
    return [best[day][1] for day in sorted(best)]


def perceived_day(moment: datetime, known: Sequence[Night], beds: Sequence[datetime]) -> date:
    """The day ``moment`` belongs to. ``beds`` is ``[n.bed for n in known]``."""
    after = bisect_right(beds, moment)
    if 0 < after < len(known):
        previous, following = known[after - 1], known[after]
        if following.day - previous.day == timedelta(days=1):
            # Both neighbouring nights were tracked, so sleep itself says which
            # day this is: awake again -> the new day, still up -> the old one.
            return following.day if moment >= previous.wake else previous.day
    return (moment - FALLBACK_ROLLOVER).date()


def hour_of(moment: datetime, day: date) -> float:
    """Local clock reading as hours after ``day``'s midnight (1am next day = 25.0)."""
    return (moment.date() - day).days * 24 + moment.hour + moment.minute / 60


def derive_days(sleep: Iterable[Run], social: Iterable[Run]) -> list[Day]:
    """Every perceived day that has a bedtime, a social run, or both."""
    known = nights(sleep)
    beds = [night.bed for night in known]
    bedtimes = {night.day: night.bed for night in known}

    last: dict[date, Run] = {}
    for run in social:
        day = perceived_day(run.start, known, beds)
        if day not in last or run.end > last[day].end:
            last[day] = run

    days = []
    for day in sorted(bedtimes.keys() | last.keys()):
        bed, latest = bedtimes.get(day), last.get(day)
        days.append(
            Day(
                day=day.isoformat(),
                bed=None if bed is None else hour_of(bed, day),
                social_end=None if latest is None else hour_of(latest.end, day),
                social_start=None if latest is None else hour_of(latest.start, day),
                social_category=None if latest is None else latest.category,
            )
        )
    return days


def load_runs(repository: Repository, stream_key: str, category: str) -> list[Run]:
    """Every run under ``category`` (and its subcategories).

    Times keep the UTC offset recorded with them, so a bedtime reads as the
    clock did wherever and whenever it was -- no timezone is assumed here.
    """
    stream = repository.get_stream(stream_key)
    if stream is None or stream.id is None:
        raise LookupError(f"no stream {stream_key!r}")
    bounds = repository.observed_range(stream.id)
    if bounds is None:
        return []
    return [
        Run(item.start.local_datetime, item.end.local_datetime, item.category_path)
        for item in repository.intervals_in_range(
            stream.id, bounds[0], bounds[1] + 1, path_prefix=category
        )
    ]


def render(days: Sequence[Day], *, sleep_category: str, social_category: str) -> str:
    payload = json.dumps(
        {
            "sleepCategory": sleep_category,
            "socialCategory": social_category,
            "days": [asdict(day) for day in days],
        }
    )
    # The JSON sits inside a <script>; a category named "</script>" must not end it.
    return _TEMPLATE.read_text(encoding="utf-8").replace(
        _PLACEHOLDER, payload.replace("<", "\\u003c")
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--home", type=Path, help="data directory (default: $MINMAX_HOME)")
    parser.add_argument("--out", type=Path, help="page to write (default: <home>/bedtime.html)")
    parser.add_argument("--stream", default="timecard")
    parser.add_argument("--sleep", default="sleep/night", help="category meaning a night's sleep")
    parser.add_argument("--social", default="social", help="category meaning socialising")
    parser.add_argument("--no-open", action="store_true", help="do not open the page")
    args = parser.parse_args(argv)

    home = (args.home or default_home()).expanduser()
    database = home / "minmax.db"
    if not database.is_file():  # opening would silently create an empty one
        print(f"no database at {database}", file=sys.stderr)
        return 2

    connection = open_database(database)
    try:
        repository = Repository(connection)
        try:
            sleep = load_runs(repository, args.stream, args.sleep)
            social = load_runs(repository, args.stream, args.social)
        except LookupError as error:
            print(str(error), file=sys.stderr)
            return 2
    finally:
        connection.close()

    days = derive_days(sleep, social)
    print(f"{home}: {len(sleep)} {args.sleep} runs, {len(social)} {args.social} runs")
    if not days:
        print("nothing to plot (is this the data directory you meant? see --home)", file=sys.stderr)
        return 1

    out = (args.out or home / "bedtime.html").expanduser().resolve()
    out.write_text(
        render(days, sleep_category=args.sleep, social_category=args.social), encoding="utf-8"
    )
    print(f"{len(days)} days -> {out}")
    if not args.no_open:
        webbrowser.open(out.as_uri())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
