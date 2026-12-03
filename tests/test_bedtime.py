"""The bedtime experiment (``experiments/bedtime``): which day does a time belong to?

All data here is invented.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from bedtime import Run, derive_days, main, nights, render

from minmax.cli import main as minmax

ZONE = ZoneInfo("America/Los_Angeles")


def at(day: int, hour: int, minute: int = 0) -> datetime:
    """A moment in June 2026. Hours past 23 roll into the following days."""
    return datetime(2026, 6, day, tzinfo=ZONE) + timedelta(hours=hour, minutes=minute)


def sleep(start: datetime, end: datetime) -> Run:
    return Run(start, end, "sleep/night")


def social(start: datetime, end: datetime, category: str = "social") -> Run:
    return Run(start, end, category)


def by_day(sleeps: list[Run], socials: list[Run]) -> dict[str, tuple[float | None, float | None]]:
    """``{day: (bedtime, last social end)}``."""
    return {d.day[-2:]: (d.bed, d.social_end) for d in derive_days(sleeps, socials)}


class TestBedtime:
    def test_going_to_bed_at_1am_is_25_00_on_the_previous_day(self) -> None:
        assert by_day([sleep(at(2, 1), at(2, 9))], []) == {"01": (25.0, None)}

    def test_going_to_bed_before_midnight_stays_on_that_day(self) -> None:
        assert by_day([sleep(at(1, 22, 30), at(2, 7))], []) == {"01": (22.5, None)}

    def test_a_very_late_night_still_counts_for_the_day_before(self) -> None:
        assert by_day([sleep(at(2, 7), at(2, 13))], []) == {"01": (31.0, None)}

    def test_waking_in_the_night_does_not_make_a_second_bedtime(self) -> None:
        runs = [sleep(at(1, 23), at(2, 3)), sleep(at(2, 3, 40), at(2, 8))]
        (night,) = nights(runs)
        assert (night.bed, night.wake) == (at(1, 23), at(2, 8))

    def test_of_two_separate_nights_on_one_day_the_longer_wins(self) -> None:
        runs = [sleep(at(1, 18), at(1, 19)), sleep(at(2, 1), at(2, 9))]
        assert by_day(runs, []) == {"01": (25.0, None)}

    def test_the_hour_is_the_wall_clock_across_a_daylight_saving_change(self) -> None:
        # US clocks jump 02:00 -> 03:00 on 2026-03-08.
        bed = datetime(2026, 3, 8, 3, 30, tzinfo=ZONE)
        (day,) = derive_days([sleep(bed, bed + timedelta(hours=7))], [])
        assert (day.day, day.bed) == ("2026-03-07", 27.5)


class TestLastSocial:
    NIGHTS = [  # noqa: RUF012 - read only
        sleep(at(1, 0), at(1, 8)),  # ends 31 May
        sleep(at(2, 1), at(2, 9)),  # ends 1 June
        sleep(at(2, 23), at(3, 7)),  # ends 2 June
    ]

    def test_socialising_after_midnight_belongs_to_the_day_not_yet_slept_off(self) -> None:
        days = by_day(self.NIGHTS, [social(at(2, 0, 15), at(2, 0, 45))])
        assert days["01"] == (25.0, 24.75)
        assert days["02"] == (23.0, None)

    def test_the_latest_ending_run_wins_whatever_order_they_arrive_in(self) -> None:
        runs = [
            social(at(1, 21), at(1, 22), "social/friends"),
            social(at(1, 12), at(1, 13)),
        ]
        day = next(d for d in derive_days(self.NIGHTS, runs) if d.day == "2026-06-01")
        assert (day.social_start, day.social_end, day.social_category) == (
            21.0,
            22.0,
            "social/friends",
        )

    def test_after_waking_early_it_is_the_new_day(self) -> None:
        # Up at 03:00 and chatting at 03:30: before the 05:00 fallback, but the
        # tracked sleep says the previous day is over.
        sleeps = [sleep(at(1, 19), at(2, 3)), sleep(at(2, 20), at(3, 4))]
        assert by_day(sleeps, [social(at(2, 3, 30), at(2, 4))])["02"] == (20.0, 4.0)

    def test_an_all_nighter_keeps_the_morning_on_the_day_before(self) -> None:
        sleeps = [sleep(at(1, 0), at(1, 8)), sleep(at(2, 7), at(2, 14))]
        assert by_day(sleeps, [social(at(2, 5, 30), at(2, 6))])["01"] == (31.0, 30.0)

    def test_without_tracked_sleep_the_day_rolls_over_at_5am(self) -> None:
        runs = [social(at(2, 4, 30), at(2, 4, 45)), social(at(4, 5, 30), at(4, 6))]
        assert by_day([], runs) == {"01": (None, 28.75), "04": (None, 6.0)}

    def test_a_missing_night_does_not_swallow_the_previous_evening(self) -> None:
        # Nothing logged for the night of 1 June: its evening must not be filed
        # under 2 June just because that is the next bedtime on record.
        sleeps = [sleep(at(1, 0), at(1, 8)), sleep(at(2, 23), at(3, 7))]
        days = by_day(sleeps, [social(at(1, 23, 30), at(1, 23, 50))])
        assert days["01"] == (None, pytest.approx(23 + 50 / 60))


def test_a_category_cannot_break_out_of_the_page() -> None:
    days = derive_days([], [social(at(1, 12), at(1, 13), "</script><b>")])
    page = render(days, sleep_category="sleep/night", social_category="social")
    assert "</script><b>" not in page


class TestCommand:
    def test_it_writes_a_page_from_an_imported_export(self, tmp_path: Path) -> None:
        export = tmp_path / "export.csv"
        export.write_text(
            "timer_id,timer_name,started_at,stopped_at,duration_seconds\n"
            "A,social/friends,2026-06-01T22:00:00-07:00,2026-06-01T23:00:00-07:00,3600\n"
            "B,sleep/night,2026-06-02T01:00:00-07:00,2026-06-02T09:00:00-07:00,28800\n"
            "C,sleep/nap,2026-06-02T15:00:00-07:00,2026-06-02T16:00:00-07:00,3600\n"
        )
        home = tmp_path / "home"
        assert minmax(["--home", str(home), "import", str(export)]) == 0

        assert main(["--home", str(home), "--no-open"]) == 0

        # Wall-clock readings come from the offset in the export, whatever zone
        # this machine is in; the nap is not a night.
        page = (home / "bedtime.html").read_text()
        (line,) = [line for line in page.splitlines() if line.startswith("const DATA = ")]
        assert json.loads(line.removeprefix("const DATA = ").removesuffix(";"))["days"] == [
            {
                "day": "2026-06-01",
                "bed": 25.0,
                "social_end": 23.0,
                "social_start": 22.0,
                "social_category": "social/friends",
            }
        ]

    def test_a_mistyped_home_is_not_created(self, tmp_path: Path) -> None:
        assert main(["--home", str(tmp_path / "nope"), "--no-open"]) == 2
        assert not (tmp_path / "nope").exists()
