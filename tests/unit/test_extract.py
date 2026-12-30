import hashlib
import json
import threading
import time
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest
import requests
from fakes import (
    GAME_PK,
    SAVANT_CSV,
    SAVANT_HEADER,
    FakeWeb,
    complete_game_csv,
    game,
    line_score,
    plays,
    response,
)
from pybaseball.datasources.statcast import get_statcast_data_from_csv

from baw.contracts import STATCAST_SCHEMA, coerce_statcast
from baw.extract import extract, new_run_id
from baw.manifest import Manifest
from baw.sources import SAVANT_CSV_URL, MlbStats, Savant, SourceError, TransientSourceError
from baw.store import LocalStore, ObjectExistsError

START, END = date(2026, 4, 1), date(2026, 4, 3)
NOW = datetime(2026, 12, 22, 21, 5, tzinfo=UTC)
PITCHES = len(SAVANT_CSV.splitlines()) - 1


def answer(url: str, params: dict[str, Any]) -> requests.Response:
    """One finished game on April 1, one cancelled on April 2, and nothing on April 3."""
    if url == SAVANT_CSV_URL:
        first_day = params["game_date_gt"] == "2026-04-01"
        return response(complete_game_csv() if first_day else SAVANT_HEADER)
    if url.endswith("/schedule"):
        cancelled = game(2, official_date="2026-04-02", code="C", status="Cancelled")
        return response({"dates": [{"games": [game(GAME_PK)]}, {"games": [cancelled]}]})
    if url.endswith("/teams"):
        clubs = [{"id": id_, "season": params["season"], "name": str(id_)} for id_ in (115, 141)]
        return response({"teams": clubs})
    if url.endswith("/people"):
        ids = params["personIds"].split(",")
        return response({"people": [{"id": int(id_), "fullName": id_} for id_ in ids]})
    assert url.endswith("/venues")
    return response({"venues": [{"id": 14, "name": "Rogers Centre"}]})


def run(web: FakeWeb, root: Path, store: LocalStore | None = None) -> Manifest:
    client = web.client()
    return extract(
        START,
        END,
        run_id="run_one",
        created_at=NOW,
        savant=Savant(client),
        mlb=MlbStats(client),
        store=store or LocalStore(root),
    )


def test_every_object_matches_its_manifest_entry(tmp_path: Path) -> None:
    manifest = run(FakeWeb(answer), tmp_path)

    assert {item.path for item in manifest.objects} == {
        "runs/run_one/statcast/game_date=2026-04-01/data.parquet",
        "runs/run_one/games/data.parquet",
        "runs/run_one/teams/data.parquet",
        "runs/run_one/players/data.parquet",
        "runs/run_one/venues/data.parquet",
    }
    for item in manifest.objects:
        data = (tmp_path / item.path).read_bytes()
        assert hashlib.sha256(data).hexdigest() == item.sha256
        assert pq.ParquetFile(tmp_path / item.path).metadata.num_rows == item.rows
    assert manifest.rows("statcast") == PITCHES
    assert manifest.rows("games") == 2


def test_pitch_file_keeps_the_pinned_schema(tmp_path: Path) -> None:
    run(FakeWeb(answer), tmp_path)

    file = pq.ParquetFile(tmp_path / "runs/run_one/statcast/game_date=2026-04-01/data.parquet")
    assert file.schema_arrow.equals(STATCAST_SCHEMA)


def test_saved_manifest_reads_back_unchanged(tmp_path: Path) -> None:
    manifest = run(FakeWeb(answer), tmp_path)

    saved = (tmp_path / Manifest.path_for("run_one")).read_text()
    assert Manifest.from_json(saved) == manifest


def with_skipped_at_bats(url: str, params: dict[str, Any]) -> requests.Response:
    """Savant has only the first and fourth at-bats. MLB has five, and pitches in two."""
    if url == SAVANT_CSV_URL and params["game_date_gt"] == "2026-04-01":
        return response(complete_game_csv(skipped=2))
    if url.endswith(f"/game/{GAME_PK}/playByPlay"):
        return plays({1: 0, 2: 0, 3: 2, 4: 5, 5: 0})
    return answer(url, params)


def test_missing_at_bats_without_pitches_are_recorded(tmp_path: Path) -> None:
    manifest = run(FakeWeb(with_skipped_at_bats), tmp_path)

    assert manifest.at_bats_without_pitches == ((GAME_PK, 2), (GAME_PK, 5))
    saved = (tmp_path / Manifest.path_for("run_one")).read_text()
    assert Manifest.from_json(saved) == manifest


def test_half_inning_called_off_before_a_pitch_is_recorded(tmp_path: Path) -> None:
    def called_off(url: str, params: dict[str, Any]) -> requests.Response:
        if url.endswith("/schedule"):
            called = game(GAME_PK, linescore=line_score(12, top=True))
            return response({"dates": [{"games": [called]}]})
        return plays({1: 5, 2: 5, 3: 0}) if "playByPlay" in url else answer(url, params)

    assert run(FakeWeb(called_off), tmp_path).at_bats_without_pitches == ((GAME_PK, 3),)


def test_only_the_last_at_bat_of_a_game_can_be_called_off(tmp_path: Path) -> None:
    """The third ends a half-inning on a pickoff. The next half-inning is missing."""

    def half_inning_missing(url: str, params: dict[str, Any]) -> requests.Response:
        if url.endswith("/schedule"):
            longer = game(GAME_PK, linescore=line_score(12, top=True))
            return response({"dates": [{"games": [longer]}]})
        return plays({1: 5, 2: 5, 3: 0, 4: 4}) if "playByPlay" in url else answer(url, params)

    assert run(FakeWeb(half_inning_missing), tmp_path).at_bats_without_pitches == ()


def test_play_by_play_is_only_asked_for_incomplete_games(tmp_path: Path) -> None:
    web = FakeWeb(answer)

    assert run(web, tmp_path).at_bats_without_pitches == ()

    assert not [url for url, _ in web.requests if "playByPlay" in url]


def test_manifest_from_before_pitchless_at_bats_can_be_read(tmp_path: Path) -> None:
    manifest = run(FakeWeb(answer), tmp_path)
    saved = json.loads(manifest.to_json())
    del saved["at_bats_without_pitches"]

    assert Manifest.from_json(json.dumps(saved)) == manifest


def test_unknown_manifest_version_is_rejected() -> None:
    with pytest.raises(ValueError, match="unsupported manifest version: 2"):
        Manifest.from_json('{"version": 2}')


def test_same_sources_give_the_same_files(tmp_path: Path) -> None:
    first = run(FakeWeb(answer), tmp_path / "first")
    second = run(FakeWeb(answer), tmp_path / "second")

    assert first == second


def test_days_without_a_listed_game_are_not_requested(tmp_path: Path) -> None:
    web = FakeWeb(answer)

    run(web, tmp_path)

    days = [params["game_date_gt"] for url, params in web.requests if url == SAVANT_CSV_URL]
    assert sorted(days) == ["2026-04-01", "2026-04-02"]


def test_source_failure_leaves_no_files(tmp_path: Path) -> None:
    def failing(url: str, params: dict[str, Any]) -> requests.Response:
        return response("gone", status=404) if url.endswith("/venues") else answer(url, params)

    with pytest.raises(SourceError):
        run(FakeWeb(failing), tmp_path)

    assert list(tmp_path.rglob("*")) == []


def test_finished_game_day_without_pitches_fails(tmp_path: Path) -> None:
    def empty(url: str, params: dict[str, Any]) -> requests.Response:
        return response(SAVANT_HEADER) if url == SAVANT_CSV_URL else answer(url, params)

    with pytest.raises(TransientSourceError, match="no pitches for 2026-04-01"):
        run(FakeWeb(empty), tmp_path)

    assert list(tmp_path.rglob("*")) == []


def test_everyone_on_the_field_is_looked_up(tmp_path: Path) -> None:
    web = FakeWeb(answer)

    run(web, tmp_path)

    [ids] = [params["personIds"] for url, params in web.requests if url.endswith("/people")]
    pitches = coerce_statcast(get_statcast_data_from_csv(SAVANT_CSV)).table.to_pylist()
    for column in ("batter", "pitcher", "fielder_2", "fielder_9", "on_1b", "on_2b"):
        expected = {str(pitch[column]) for pitch in pitches if pitch[column]}
        assert expected, f"the fixture has no {column}"
        assert expected <= set(ids.split(",")), column


def test_complete_run_has_no_warnings(tmp_path: Path) -> None:
    assert run(FakeWeb(answer), tmp_path).warnings == ()


def test_gaps_in_the_sources_are_reported(tmp_path: Path) -> None:
    def with_gaps(url: str, params: dict[str, Any]) -> requests.Response:
        if url.endswith("/schedule"):
            return response({"dates": [{"games": [game(GAME_PK), game(7)]}]})
        if url.endswith("/people"):
            first, *_ = answer(url, params).json()["people"]
            return response({"people": [first]})
        if url.endswith("/venues"):
            return response({"venues": []})
        return answer(url, params)

    warnings = run(FakeWeb(with_gaps), tmp_path).warnings

    assert "finished games without pitches: 7" in warnings
    assert "venues not found: 14" in warnings
    assert any(warning.startswith("players not found: ") for warning in warnings)


def test_game_without_a_venue_id_is_not_a_gap(tmp_path: Path) -> None:
    def without_venue(url: str, params: dict[str, Any]) -> requests.Response:
        if url.endswith("/schedule"):
            return response(
                {"dates": [{"games": [game(GAME_PK, venue={"link": "/api/v1/venues/null"})]}]}
            )
        return answer(url, params)

    web = FakeWeb(without_venue)

    assert run(web, tmp_path).warnings == ()
    assert not [url for url, _ in web.requests if url.endswith("/venues")]


def test_interrupted_run_has_no_manifest(tmp_path: Path) -> None:
    class FailingStore(LocalStore):
        def write(self, path: str, data: bytes) -> None:
            if "/venues/" in path:
                raise OSError("disk full")
            super().write(path, data)

    with pytest.raises(OSError, match="disk full"):
        run(FakeWeb(answer), tmp_path, FailingStore(tmp_path))

    assert (tmp_path / "runs/run_one/games/data.parquet").exists()
    assert not (tmp_path / Manifest.path_for("run_one")).exists()


def test_savant_gets_at_most_two_requests_at_once(tmp_path: Path) -> None:
    lock = threading.Lock()
    active = 0
    busiest = 0

    def slow(url: str, params: dict[str, Any]) -> requests.Response:
        nonlocal active, busiest
        if url.endswith("/schedule"):
            games = [game(n, official_date=f"2026-04-0{n % 3 + 1}", code="C") for n in range(3)]
            return response({"dates": [{"games": games}]})
        if url != SAVANT_CSV_URL:
            return answer(url, params)
        with lock:
            active += 1
            busiest = max(busiest, active)
        time.sleep(0.05)
        with lock:
            active -= 1
        return response(SAVANT_HEADER)

    run(FakeWeb(slow), tmp_path)

    assert busiest == 2


def test_run_cannot_be_written_twice(tmp_path: Path) -> None:
    run(FakeWeb(answer), tmp_path)

    with pytest.raises(ObjectExistsError):
        run(FakeWeb(answer), tmp_path)


def test_new_source_column_is_reported(tmp_path: Path) -> None:
    def with_new_column(url: str, params: dict[str, Any]) -> requests.Response:
        if url != SAVANT_CSV_URL:
            return answer(url, params)
        header, *rows = answer(url, params).text.splitlines()
        return response("\n".join([f'{header},"new_metric"', *(f'{row},"7"' for row in rows)]))

    manifest = run(FakeWeb(with_new_column), tmp_path)

    assert "2026-04-01: new source columns kept as text: new_metric" in manifest.warnings


def test_run_id_is_safe_in_a_table_name() -> None:
    assert new_run_id(START, END, NOW) == "20260401_20260403_20261222t210500z"
