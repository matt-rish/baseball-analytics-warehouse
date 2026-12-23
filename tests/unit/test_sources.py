from datetime import date
from typing import Any

import pytest
import requests
from fakes import SAVANT_CSV, SAVANT_HEADER, FakeWeb, plays, response

from baw import sources
from baw.sources import MlbStats, Savant, SourceError, TransientSourceError

DAY = date(2026, 4, 1)


def test_savant_is_asked_for_every_game_type() -> None:
    web = FakeWeb([response(SAVANT_CSV)])

    Savant(web.client()).pitches(DAY, expect_pitches=True)

    [(_, params)] = web.requests
    assert "hfGT" not in params
    assert params["game_date_gt"] == params["game_date_lt"] == "2026-04-01"


@pytest.mark.parametrize(
    "failure",
    [
        response("busy", status=503),
        response("slow down", status=429),
        requests.ConnectionError("reset"),
        requests.Timeout("too slow"),
        requests.exceptions.ChunkedEncodingError("download cut off"),
        requests.exceptions.ContentDecodingError("damaged download"),
        response("<html>Maintenance</html>"),
        response(SAVANT_HEADER),
    ],
    ids=[
        "server error",
        "rate limit",
        "connection",
        "timeout",
        "cut off",
        "damaged",
        "web page",
        "empty",
    ],
)
def test_savant_is_asked_again_after_a_temporary_failure(
    failure: requests.Response | Exception,
) -> None:
    web = FakeWeb([failure, response(SAVANT_CSV)])

    batch = Savant(web.client()).pitches(DAY, expect_pitches=True)

    assert batch.table.num_rows == len(SAVANT_CSV.splitlines()) - 1
    assert len(web.requests) == 2


def test_empty_game_day_fails_after_the_last_attempt() -> None:
    web = FakeWeb(lambda url, params: response(SAVANT_HEADER))

    with pytest.raises(TransientSourceError, match="no pitches for 2026-04-01"):
        Savant(web.client()).pitches(DAY, expect_pitches=True)

    assert len(web.requests) == 5
    assert web.waits == [4, 8, 16, 30]


def test_every_retry_asks_for_a_fresh_copy() -> None:
    web = FakeWeb([response(SAVANT_HEADER), response(SAVANT_HEADER), response(SAVANT_CSV)])

    Savant(web.client()).pitches(DAY, expect_pitches=True)

    first, second, third = (params for _, params in web.requests)
    assert first == {key: value for key, value in second.items() if key != "_"}
    assert second["_"] != third["_"]


def test_pitches_from_another_date_fail() -> None:
    web = FakeWeb(lambda url, params: response(SAVANT_CSV))

    with pytest.raises(SourceError, match="pitches from another date for 2026-04-02"):
        Savant(web.client()).pitches(date(2026, 4, 2), expect_pitches=True)


def test_empty_day_is_fine_when_no_game_was_finished() -> None:
    web = FakeWeb([response(SAVANT_HEADER)])

    assert Savant(web.client()).pitches(DAY, expect_pitches=False).table.num_rows == 0


def test_permanent_failure_is_not_retried() -> None:
    web = FakeWeb([response("not found", status=404)])

    with pytest.raises(SourceError, match="HTTP 404"):
        Savant(web.client()).pitches(DAY, expect_pitches=True)

    assert len(web.requests) == 1


def test_cut_off_results_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sources, "SAVANT_ROW_LIMIT", len(SAVANT_CSV.splitlines()) - 1)
    web = FakeWeb([response(SAVANT_CSV)])

    with pytest.raises(SourceError, match="cut off its results"):
        Savant(web.client()).pitches(DAY, expect_pitches=True)


def test_teams_outside_mlb_are_looked_up_one_by_one() -> None:
    def answer(url: str, params: dict[str, Any]) -> requests.Response:
        assert params["season"] == 2026
        if url.endswith("/teams"):
            return response({"teams": [{"id": 115}, {"id": 141}]})
        return response({"teams": [{"id": int(url.rsplit("/", 1)[1])}]})

    web = FakeWeb(answer)

    teams = MlbStats(web.client()).teams(2026, [792, 115])

    assert [team["id"] for team in teams] == [115, 792]
    assert [url.rsplit("/", 1)[1] for url, _ in web.requests] == ["teams", "792"]


def test_unknown_team_fails() -> None:
    web = FakeWeb([response({"teams": []}), response({"teams": []})])

    with pytest.raises(SourceError, match="no team 792 in 2026"):
        MlbStats(web.client()).teams(2026, [792])


def test_players_are_requested_in_batches() -> None:
    def answer(url: str, params: dict[str, Any]) -> requests.Response:
        return response({"people": [{"id": int(id_)} for id_ in params["personIds"].split(",")]})

    web = FakeWeb(answer)

    people = MlbStats(web.client()).people([*range(1, 151), 1])

    assert [person["id"] for person in people] == list(range(1, 151))
    assert [len(params["personIds"].split(",")) for _, params in web.requests] == [100, 50]


def test_schedule_asks_for_line_scores() -> None:
    web = FakeWeb([response({"dates": []})])

    MlbStats(web.client()).schedule(DAY, DAY)

    [(_, params)] = web.requests
    assert params["hydrate"] == "linescore"


def test_unexpected_mlb_reply_is_retried() -> None:
    unexpected = [response("<html>"), response("[]"), response({"message": "try later"})]
    web = FakeWeb([*unexpected, response({"dates": []})])

    assert MlbStats(web.client()).schedule(DAY, DAY) == []


def test_at_bats_come_from_the_play_by_play() -> None:
    web = FakeWeb([plays({1: 4, 2: 0, 3: 1})])

    assert MlbStats(web.client()).at_bats(823079) == {1: True, 2: False, 3: True}

    [(url, _)] = web.requests
    assert url.endswith("/game/823079/playByPlay")


def one_play(balls: int, strikes: int, *events: str) -> dict[str, Any]:
    return {
        "about": {"atBatIndex": 0},
        "count": {"balls": balls, "strikes": strikes},
        "playEvents": [{"type": event} for event in events],
    }


@pytest.mark.parametrize(
    ("play", "is_listed"),
    [
        pytest.param(one_play(0, 0, "pickoff"), False, id="pickoff before a pitch"),
        pytest.param(one_play(0, 0, "no_pitch"), False, id="placeholder without a call"),
        pytest.param(one_play(0, 0, "pickoff", "pitch"), True, id="first pitch hit into play"),
        pytest.param(one_play(4, 0, *["no_pitch"] * 4), True, id="intentional walk"),
        pytest.param(one_play(0, 1, "no_pitch", "pickoff"), True, id="automatic strike"),
        pytest.param(one_play(0, 0), True, id="nothing recorded"),
    ],
)
def test_savant_lists_at_bats_with_a_pitch_or_an_automatic_call(
    play: dict[str, Any], is_listed: bool
) -> None:
    web = FakeWeb([response({"allPlays": [play]})])

    assert MlbStats(web.client()).at_bats(1) == {1: is_listed}


@pytest.mark.parametrize("missing", ["about", "count", "playEvents"])
def test_incomplete_play_by_play_fails(missing: str) -> None:
    play = one_play(0, 0, "pickoff")
    del play[missing]

    with pytest.raises(SourceError, match="unexpected play-by-play for game 1"):
        MlbStats(FakeWeb([response({"allPlays": [play]})]).client()).at_bats(1)


def test_play_by_play_without_event_types_fails() -> None:
    play = one_play(0, 0) | {"playEvents": [{"isPitch": False}]}

    with pytest.raises(SourceError, match="unexpected play-by-play for game 1"):
        MlbStats(FakeWeb([response({"allPlays": [play]})]).client()).at_bats(1)
