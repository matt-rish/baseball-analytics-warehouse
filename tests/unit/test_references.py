from datetime import date
from typing import Any

import pytest
from fakes import game

from baw.references import games_table, players_table, teams_table, venues_table

APRIL = (date(2026, 4, 1), date(2026, 4, 30))


def test_finished_game_wins_over_its_other_listings() -> None:
    postponed = game(code="D", status="Postponed")
    finished = game()

    for listings in ([postponed, finished], [finished, postponed]):
        rows = games_table(listings, *APRIL).to_pylist()
        assert [(row["game_pk"], row["status"]) for row in rows] == [(1, "Final")]


def test_suspended_game_keeps_its_original_start() -> None:
    original = game(gameDate="2026-04-01T17:07:00Z")
    resumed = game(gameDate="2026-08-31T20:10:00Z")

    for listings in ([original, resumed], [resumed, original]):
        [row] = games_table(listings, *APRIL).to_pylist()
        assert row["start_time"].month == 4


def test_unfinished_game_keeps_its_latest_listing() -> None:
    postponed = game(code="D", status="Postponed", gameDate="2026-04-01T17:07:00Z")
    cancelled = game(code="C", status="Cancelled", gameDate="2026-04-20T17:07:00Z")

    for listings in ([postponed, cancelled], [cancelled, postponed]):
        [row] = games_table(listings, *APRIL).to_pylist()
        assert (row["status"], row["start_time"].day) == ("Cancelled", 20)


def test_game_moved_out_of_the_range_is_left_to_its_new_date() -> None:
    listings = [game(1), game(2, official_date="2026-09-01", code="D", status="Postponed")]

    assert games_table(listings, *APRIL).column("game_pk").to_pylist() == [1]


def test_tied_game_has_scores_and_no_winner() -> None:
    teams = {
        "away": {"team": {"id": 115}, "score": 4},
        "home": {"team": {"id": 141}, "score": 4},
    }

    [row] = games_table([game(teams=teams)], *APRIL).to_pylist()

    assert (row["away_score"], row["home_score"]) == (4, 4)


def test_line_score_is_read_and_may_be_missing() -> None:
    linescore = {
        "currentInning": 9,
        "isTopInning": True,
        "teams": {"away": {"hits": 7}, "home": {"hits": 5}},
    }
    listings = [game(1, linescore=linescore), game(2, code="C", linescore=None)]

    played, cancelled = games_table(listings, *APRIL).to_pylist()

    columns = ("last_inning", "last_half", "away_hits", "home_hits")
    assert [played[column] for column in columns] == [9, "Top", 7, 5]
    assert [cancelled[column] for column in columns] == [None] * 4


@pytest.mark.parametrize("missing", [{}, {"league": None, "division": None}, {"league": {}}])
def test_team_without_a_league_or_division(missing: dict[str, Any]) -> None:
    [row] = teams_table([{"id": 343, "season": 2026, "name": "Huskies"} | missing]).to_pylist()

    assert row["name"] == "Huskies"
    assert row["league_id"] is None
    assert row["division_name"] is None


def test_game_without_a_venue_id() -> None:
    [row] = games_table([game(venue={"link": "/api/v1/venues/null"})], *APRIL).to_pylist()

    assert row["venue_id"] is None


def test_player_with_only_a_name() -> None:
    [row] = players_table([{"id": 1, "fullName": "New Player"}]).to_pylist()

    assert row["full_name"] == "New Player"
    assert row["bat_side_code"] is None


def test_venue_without_field_details() -> None:
    [row] = venues_table([{"id": 1, "name": "Backfield"}]).to_pylist()

    assert row["name"] == "Backfield"
    assert row["latitude"] is None
    assert row["center"] is None
