"""Keeps the numbers and exceptions in docs/rebuild.md consistent with themselves and the code."""

import re
from pathlib import Path

import pytest

from baw.accepted_gaps import ACCEPTED_GAPS
from baw.config import SEASONS, SNAPSHOT_THROUGH_DATE

RECORD = Path(__file__).parents[2] / "docs/rebuild.md"
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def table(heading: str) -> list[list[str]]:
    """Return the cells of the first table under a heading, without the line below its header."""
    section = RECORD.read_text().split(f"\n## {heading}\n")[1].split("\n## ")[0]
    rows = [line for line in section.splitlines() if line.startswith("|")]
    return [[cell.strip() for cell in row.strip("|").split("|")] for row in (rows[0], *rows[2:])]


def number(cell: str) -> int:
    return int(cell.replace(",", ""))


def test_every_month_of_the_snapshot_has_a_pitch_count() -> None:
    header, *rows = table("Pitches per month")

    assert header == ["Month", *map(str, SEASONS)]
    assert [row[0] for row in rows] == [*MONTHS, "**Total**"]
    for month, row in enumerate(rows[:-1], start=1):
        for season, cell in zip(SEASONS, row[1:], strict=True):
            is_covered = (season, month) <= (
                SNAPSHOT_THROUGH_DATE.year,
                SNAPSHOT_THROUGH_DATE.month,
            )
            assert (cell != "") == is_covered, f"{season}-{month:02}"


@pytest.mark.parametrize("season", SEASONS)
def test_months_add_up_to_the_season(season: int) -> None:
    header, *rows, total = table("Pitches per month")
    column = header.index(str(season))
    seasons = {row[0]: row for row in table("Seasons")[1:]}

    pitches = sum(number(row[column]) for row in rows if row[column])

    assert pitches == number(total[column].strip("*"))
    assert pitches == number(seasons[str(season)][-1])


def test_seasons_add_up_to_the_snapshot() -> None:
    _, *seasons, total = table("Seasons")

    for column in range(1, len(total)):
        expected = sum(number(row[column]) for row in seasons)
        assert number(total[column].strip("*")) == expected


def test_summary_gives_the_same_totals() -> None:
    summary = dict(re.findall(r"^\| (.+?) \| (.+?) \|$", RECORD.read_text(), re.MULTILINE))
    _, _, games, pitches = (cell.strip("*") for cell in table("Seasons")[-1])

    assert summary["Pitches"].startswith(f"{pitches} in {games} games")


def test_no_project_bucket_or_address_is_named() -> None:
    """The repository is public. The bucket of a project is called baw-<project ID>."""
    names = (r"gs://", r"\bbaw-\w", r"[\w-]+[.:]baw_", r"GCP_PROJECT_\w+=", r"--project", r"\w@\w")

    assert re.findall("|".join(names), RECORD.read_text()) == []


def test_every_reviewed_exception_is_listed() -> None:
    _, *rows = table("Reviewed exceptions")

    listed = {number(game): (gaps, reason) for game, _, gaps, reason in rows}

    assert listed == {game: (gap.gaps, gap.reason) for game, gap in ACCEPTED_GAPS.items()}
