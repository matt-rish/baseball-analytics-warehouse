"""Extract a date range from the sources into immutable Parquet files."""

from __future__ import annotations

import hashlib
import io
from collections.abc import Iterable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from baw.contracts import PLAYER_COLUMNS, StatcastBatch, schema_fingerprint
from baw.manifest import ExtractedObject, Manifest
from baw.references import COMPLETED, games_table, players_table, teams_table, venues_table
from baw.sources import MlbStats, Savant
from baw.store import ObjectStore

SAVANT_WORKERS = 2
"""Savant stalled and returned empty files when sent four requests at once."""


def new_run_id(start: date, end: date, now: datetime) -> str:
    """Name a run so that it sorts by range and is safe in a BigQuery table name."""
    return f"{start:%Y%m%d}_{end:%Y%m%d}_{now.astimezone(UTC):%Y%m%dt%H%M%Sz}"


def extract(
    start: date,
    end: date,
    *,
    run_id: str,
    created_at: datetime,
    savant: Savant,
    mlb: MlbStats,
    store: ObjectStore,
) -> Manifest:
    """Write one file per game date and per reference entity, then the manifest."""
    if start > end:
        raise ValueError(f"start {start} is after end {end}")

    games = games_table(mlb.schedule(start, end), start, end)
    batches = _pitches_by_day(games, savant)

    player_ids = _distinct(batches.values(), PLAYER_COLUMNS)
    references = _reference_tables(games, player_ids, mlb)
    without_pitches = tuple(_at_bats_without_pitches(batches.values(), games, mlb))

    # Every source has answered by now, so a source failure leaves nothing behind.
    objects = [
        _write(store, run_id, "statcast", batch.table, f"game_date={day}/")
        for day, batch in batches.items()
        if batch.table.num_rows
    ]
    objects += [_write(store, run_id, entity, table) for entity, table in references.items()]
    manifest = Manifest(
        run_id=run_id,
        start_date=start,
        end_date=end,
        created_at=created_at,
        objects=tuple(objects),
        warnings=(
            *_schema_warnings(batches),
            *_gap_warnings(games, references, player_ids, _distinct(batches.values(), ["game_pk"])),
        ),
        at_bats_without_pitches=without_pitches,
    )
    # Written last, so a run without a manifest is known to be incomplete.
    store.write(Manifest.path_for(run_id), manifest.to_json().encode())
    return manifest


def _pitches_by_day(games: pa.Table, savant: Savant) -> dict[date, StatcastBatch]:
    completed_days: dict[date, bool] = {}
    for game in games.select(["official_date", "status_code"]).to_pylist():
        day = game["official_date"]
        completed_days[day] = completed_days.get(day, False) or game["status_code"] == COMPLETED

    def fetch(day: date) -> StatcastBatch:
        return savant.pitches(day, expect_pitches=completed_days[day])

    days = sorted(completed_days)
    with ThreadPoolExecutor(SAVANT_WORKERS) as pool:
        return dict(zip(days, pool.map(fetch, days), strict=True))


def _reference_tables(
    games: pa.Table, player_ids: Iterable[int], mlb: MlbStats
) -> dict[str, pa.Table]:
    teams_by_season: dict[int, set[int]] = {}
    for game in games.select(["season", "away_team_id", "home_team_id"]).to_pylist():
        teams = teams_by_season.setdefault(game["season"], set())
        teams.update((game["away_team_id"], game["home_team_id"]))

    return {
        "games": games,
        "teams": teams_table(
            team
            for season, team_ids in sorted(teams_by_season.items())
            for team in mlb.teams(season, team_ids)
        ),
        "players": players_table(mlb.people(player_ids)),
        "venues": venues_table(mlb.venues(_ids(games, "venue_id"))),
    }


def _at_bats_without_pitches(
    batches: Iterable[StatcastBatch], games: pa.Table, mlb: MlbStats
) -> Iterator[tuple[int, int]]:
    """Find the at-bats that Savant leaves out because they ended before a pitch.

    MLB is asked only about games with a gap in their at-bats, or whose line score goes on after
    the last one.
    """
    columns = ["game_pk", "at_bat_number", "inning", "inning_topbot"]
    at_bats: dict[int, dict[int, tuple[int, str]]] = {}
    for batch in batches:
        for row in batch.table.group_by(columns).aggregate([]).to_pylist():
            half_inning = (row["inning"], row["inning_topbot"])
            at_bats.setdefault(row["game_pk"], {})[row["at_bat_number"]] = half_inning
    ends = {
        game["game_pk"]: (game["last_inning"], game["last_half"])
        for game in games.select(["game_pk", "last_inning", "last_half"]).to_pylist()
    }
    for game_pk in sorted(at_bats):
        found = at_bats[game_pk]
        last = max(found)
        if len(found) < last or found[last] != ends.get(game_pk):
            at_bats_at_mlb = mlb.at_bats(game_pk)
            for at_bat_number, is_listed in sorted(at_bats_at_mlb.items()):
                if is_listed or at_bat_number in found:
                    continue
                # After Savant's last at-bat, only the game's very last one was called off. Any
                # other is followed by at-bats that are missing.
                if at_bat_number < last or at_bat_number == max(at_bats_at_mlb):
                    yield game_pk, at_bat_number


def _distinct(batches: Iterable[StatcastBatch], columns: Iterable[str]) -> set[int]:
    names = list(columns)
    return {
        value
        for batch in batches
        for name in names
        for value in pc.unique(batch.table.column(name)).to_pylist()
        if value is not None
    }


def _write(
    store: ObjectStore, run_id: str, entity: str, table: pa.Table, partition: str = ""
) -> ExtractedObject:
    buffer = io.BytesIO()
    pq.write_table(table, buffer, compression="zstd")
    data = buffer.getvalue()
    path = f"runs/{run_id}/{entity}/{partition}data.parquet"
    store.write(path, data)
    return ExtractedObject(
        entity=entity,
        path=path,
        rows=table.num_rows,
        sha256=hashlib.sha256(data).hexdigest(),
        schema_fingerprint=schema_fingerprint(table.schema),
    )


def _schema_warnings(batches: Mapping[date, StatcastBatch]) -> Iterable[str]:
    for day, batch in batches.items():
        if batch.new_columns:
            yield f"{day}: new source columns kept as text: {', '.join(batch.new_columns)}"
        if batch.missing_columns:
            yield f"{day}: missing source columns left empty: {', '.join(batch.missing_columns)}"


def _gap_warnings(
    games: pa.Table,
    references: Mapping[str, pa.Table],
    player_ids: set[int],
    games_with_pitches: set[int],
) -> Iterable[str]:
    """Report what the sources left out. Reconciliation decides whether a gap is acceptable."""
    finished = games.filter(pc.equal(games.column("status_code"), COMPLETED))
    gaps = {
        "finished games without pitches": _ids(finished, "game_pk") - games_with_pitches,
        "players not found": player_ids - _ids(references["players"], "player_id"),
        "venues not found": _ids(games, "venue_id") - _ids(references["venues"], "venue_id"),
    }
    for gap, ids in gaps.items():
        if ids:
            yield f"{gap}: {', '.join(str(id_) for id_ in sorted(ids))}"


def _ids(table: pa.Table, column: str) -> set[int]:
    return {value for value in table.column(column).to_pylist() if value is not None}
