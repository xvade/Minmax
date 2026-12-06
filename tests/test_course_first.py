"""Viewing ``school/<category>/<course>`` as ``school/<course>/<category>``.

All data here is invented. What matters: the swap reaches every read that
carries a path (including what a ``prefix`` means), nothing stored changes, and
nothing outside Timecard's school branch moves.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, timedelta
from pathlib import Path

import pytest

from minmax.api import InProcessClient, StreamKind
from minmax.core import paths
from minmax.ingest import importer_for, run_import
from minmax.storage.database import open_database
from minmax.storage.repository import Repository

HOUR = 3600
DAY = date(2026, 6, 1)
HEADER = "run_id,timer_id,timer_name,started_at,stopped_at,duration_seconds\n"

#: (timer name, start hour, hours)
RUNS = (
    ("school/homework/CS101", 8, 1),
    ("school/lecture/CS101", 9, 2),
    ("school/homework/MATH2", 11, 3),
    ("school/homework/MATH2/problem set", 14, 1),
    ("school/admin", 15, 1),
    ("media/gaming/chess", 16, 1),
)


@pytest.mark.parametrize(
    ("stored", "shown"),
    [
        ("school/homework/CS101", "school/CS101/homework"),
        ("school/homework/CS101/essay", "school/CS101/homework/essay"),
        ("school/admin", "school/admin"),
        ("school", "school"),
        ("media/gaming/chess", "media/gaming/chess"),
        ("work/school/homework/CS101", "work/school/homework/CS101"),
        ("schooling/homework/CS101", "schooling/homework/CS101"),
    ],
)
def test_swap(stored: str, shown: str) -> None:
    assert paths.course_first(stored) == shown
    assert paths.course_first(shown) == stored  # its own inverse, so no collisions


@pytest.fixture
def client(tmp_path: Path) -> Iterator[InProcessClient]:
    source = tmp_path / "timecard.csv"
    rows = [
        f"r{index},t{index},{name},2026-06-01T{start:02}:00:00+00:00,"
        f"2026-06-01T{start + hours:02}:00:00+00:00,{hours * HOUR}\n"
        for index, (name, start, hours) in enumerate(RUNS)
    ]
    source.write_text(HEADER + "".join(rows))
    connection = open_database(tmp_path / "minmax.db")
    repository = Repository(connection)
    run_import(repository, importer_for(repository, "timecard"), source, home=tmp_path)
    yield InProcessClient(repository, timezone=UTC, home=tmp_path)
    connection.close()


def shown_totals(client: InProcessClient, prefix: str | None = None) -> dict[str, int]:
    view = client.day("timecard", DAY, prefix=prefix)
    return {item.category_path: item.seconds // HOUR for item in view.totals}


def stored_paths() -> set[str]:
    return {name for name, _, _ in RUNS}


def test_off_by_default(client: InProcessClient) -> None:
    (summary,) = [s for s in client.streams() if s.key == "timecard"]
    assert summary.offers_course_first and not summary.course_first
    assert set(shown_totals(client)) == stored_paths()


def test_every_read_shows_course_first(client: InProcessClient) -> None:
    client.set_course_first("timecard", True)
    expected = {
        "school/CS101/homework": 1,
        "school/CS101/lecture": 2,
        "school/MATH2/homework": 3,
        "school/MATH2/homework/problem set": 1,
        "school/admin": 1,
        "media/gaming/chess": 1,
    }

    assert shown_totals(client) == expected
    day = client.day("timecard", DAY)
    assert {r.category_path for r in day.records} == set(expected)
    # recorded_path too, or the inspector would claim each run had been refiled.
    assert all(r.recorded_path == r.category_path for r in day.records)

    window = client.window("timecard", DAY, DAY + timedelta(days=1))
    assert {r.category_path for r in window.records} == set(expected)
    assert {t.category_path for t in window.days[0].totals} == set(expected)

    totals = client.range_totals("timecard", DAY, DAY)
    assert {s.category_path: s.seconds // HOUR for s in totals.slices} == expected

    assert client.category_paths("timecard") == sorted(expected)
    assert client.category_paths("timecard", as_stored=True) == sorted(stored_paths())


def test_prefix_means_what_is_shown(client: InProcessClient) -> None:
    client.set_course_first("timecard", True)

    assert shown_totals(client, "school/CS101") == {
        "school/CS101/homework": 1,
        "school/CS101/lecture": 2,
    }
    assert shown_totals(client, "school/MATH2/homework") == {
        "school/MATH2/homework": 3,
        "school/MATH2/homework/problem set": 1,
    }
    assert shown_totals(client, "media") == {"media/gaming/chess": 1}
    assert sum(shown_totals(client, "school").values()) == 8
    # The old shape no longer names anything.
    assert shown_totals(client, "school/homework") == {}


def test_trends_drill_down_by_course_then_category(client: InProcessClient) -> None:
    client.set_course_first("timecard", True)

    def series(prefix: str) -> dict[str, float]:
        view = client.trends("timecard", prefix=prefix)
        return {item.label: item.total / HOUR for item in view.series}

    assert series("school") == {"school/CS101": 3, "school/MATH2": 4, "school/admin": 1}
    assert series("school/CS101") == {"school/CS101/homework": 1, "school/CS101/lecture": 2}


def test_applies_under_a_saved_view(client: InProcessClient) -> None:
    # The view is defined, and matched, on the paths as imported.
    client.create_view("hw", "Homework", "timecard", category_path="school/homework")
    client.set_course_first("timecard", True)
    expected = {
        "school/CS101/homework": 1,
        "school/MATH2/homework": 3,
        "school/MATH2/homework/problem set": 1,
    }

    day = client.day("timecard", DAY, view="hw")
    assert {t.category_path for t in day.totals} == set(expected)
    totals = client.range_totals("timecard", DAY, DAY, view="hw")
    assert {s.category_path: s.seconds // HOUR for s in totals.slices} == expected
    trends = client.trends("timecard", prefix="school", view="hw")
    assert {s.label for s in trends.series} == {"school/CS101", "school/MATH2"}
    narrowed = client.window("timecard", DAY, DAY, prefix="school/CS101", view="hw")
    assert {r.category_path for r in narrowed.records} == {"school/CS101/homework"}


def test_nothing_stored_changes_and_it_is_remembered(
    client: InProcessClient, tmp_path: Path
) -> None:
    client.set_course_first("timecard", True)

    reopened = open_database(tmp_path / "minmax.db")
    try:
        repository = Repository(reopened)
        stream = repository.get_stream("timecard")
        assert stream is not None and stream.id is not None and stream.course_first
        assert {c.path for c in repository.list_categories(stream.id)} == stored_paths()
    finally:
        reopened.close()

    client.set_course_first("timecard", False)
    assert set(shown_totals(client)) == stored_paths()


def test_only_the_timetracking_stream_offers_it(client: InProcessClient) -> None:
    client.create_stream("calendar", "Calendar", StreamKind.INTERVAL)
    offered = {s.key for s in client.streams() if s.offers_course_first}
    assert offered == {"timecard"}
    with pytest.raises(ValueError):
        client.set_course_first("calendar", True)
    with pytest.raises(LookupError):
        client.set_course_first("nope", True)
