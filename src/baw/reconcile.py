"""Compare a loaded run with its manifest and its own reference data."""

from __future__ import annotations

import hashlib
import io
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from enum import StrEnum
from functools import partial
from typing import Any

import pyarrow.parquet as pq

from baw.accepted_gaps import ACCEPTED_GAPS
from baw.contracts import PITCH_KEY, PLAYER_COLUMNS, schema_fingerprint
from baw.load import ENTITY_SCHEMAS, StagedRun
from baw.manifest import Manifest
from baw.references import COMPLETED
from baw.store import ObjectMissingError, ObjectStore
from baw.warehouse import Warehouse, run_together

GAME_TYPES = ("E", "S", "R", "A", "F", "D", "L", "W")
"""Game types seen so far. A new one is kept and reported, then added here."""

PRESEASON = ("E", "S")
"""Preseason games are not always fully recorded, so their gaps are reported but accepted."""

HIT_EVENTS = ("single", "double", "triple", "home_run")

KEYS = {
    "statcast": PITCH_KEY,
    "games": ("game_pk",),
    "teams": ("team_id", "season"),
    "players": ("player_id",),
    "venues": ("venue_id",),
}

EXAMPLES = 5


class Status(StrEnum):
    PASSED = "passed"
    WARNED = "warned"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class CheckResult:
    name: str
    status: Status
    detail: str = ""


class ReconciliationError(RuntimeError):
    """Raised when a run must not be published."""


def reconcile(staged: StagedRun, store: ObjectStore, warehouse: Warehouse) -> list[CheckResult]:
    """Run every check, even after one fails. Only SELECT statements are sent."""
    manifest, tables = staged.manifest, staged.tables
    in_warehouse = (
        partial(_check_row_counts, manifest),
        _check_required_values,
        _check_duplicate_keys,
        _check_game_coverage,
        partial(_check_game_completeness, manifest),
        _check_plate_appearances,
        _check_references,
        _check_game_types,
    )
    return [
        *_check_objects(manifest, store),
        _check_source_schema(manifest),
        *run_together([partial(check, warehouse, tables) for check in in_warehouse]),
    ]


def require_publishable(results: Iterable[CheckResult]) -> None:
    failed = [result for result in results if result.status is Status.FAILED]
    if failed:
        raise ReconciliationError("; ".join(f"{result.name}: {result.detail}" for result in failed))


def _check_objects(manifest: Manifest, store: ObjectStore) -> Iterator[CheckResult]:
    checksums, fingerprints, rows = [], [], []
    for item in manifest.objects:
        try:
            data = store.read(item.path)
        except ObjectMissingError:
            checksums.append(f"{item.path} is missing")
            continue
        if hashlib.sha256(data).hexdigest() != item.sha256:
            checksums.append(f"{item.path} has changed")
            continue
        file = pq.ParquetFile(io.BytesIO(data))
        if schema_fingerprint(file.schema_arrow) != item.schema_fingerprint:
            fingerprints.append(item.path)
        if file.metadata.num_rows != item.rows:
            rows.append(item.path)
    yield _failed_if("object_checksum", checksums, "damaged objects")
    yield _failed_if("schema_fingerprint", fingerprints, "schema differs from the manifest")
    yield _failed_if("object_rows", rows, "row count differs from the manifest")


def _check_source_schema(manifest: Manifest) -> CheckResult:
    changes = [warning for warning in manifest.warnings if "source columns" in warning]
    return _result("source_schema", Status.WARNED, changes, "days with changed columns")


def _check_row_counts(
    manifest: Manifest, warehouse: Warehouse, tables: Mapping[str, str]
) -> CheckResult:
    differences = []
    for entity, table in tables.items():
        [row] = warehouse.query(f"select count(*) as loaded from {table}")
        if row["loaded"] != manifest.rows(entity):
            differences.append(f"{entity} {row['loaded']} of {manifest.rows(entity)}")
    return _failed_if("row_count", differences, "tables with missing or extra rows")


def _check_required_values(warehouse: Warehouse, tables: Mapping[str, str]) -> CheckResult:
    problems = []
    for entity, schema in ENTITY_SCHEMAS.items():
        counts = ", ".join(
            f"sum(case when {field.name} is null then 1 else 0 end) as {field.name}"
            for field in schema
            if not field.nullable
        )
        [row] = warehouse.query(f"select {counts} from {tables[entity]}")
        problems += [f"{entity}.{column} {missing}" for column, missing in row.items() if missing]
    return _failed_if("required_values", problems, "columns with missing values")


def _check_duplicate_keys(warehouse: Warehouse, tables: Mapping[str, str]) -> CheckResult:
    problems = []
    for entity, key in KEYS.items():
        columns = ", ".join(key)
        repeated = warehouse.query(
            f"select {columns} from {tables[entity]} group by {columns} having count(*) > 1"
        )
        problems += [f"{entity} {_describe(row)}" for row in repeated]
    return _failed_if("duplicate_keys", problems, "repeated keys")


def _check_game_coverage(warehouse: Warehouse, tables: Mapping[str, str]) -> CheckResult:
    without_pitches = warehouse.query(f"""
        select g.game_pk
        from {tables["games"]} as g
        left join (select distinct game_pk from {tables["statcast"]}) as p on p.game_pk = g.game_pk
        where g.status_code = '{COMPLETED}' and p.game_pk is null
    """)
    without_game = warehouse.query(f"""
        select distinct p.game_pk
        from {tables["statcast"]} as p
        left join {tables["games"]} as g on g.game_pk = p.game_pk
        where g.game_pk is null
    """)
    problems = [f"no pitches for game {row['game_pk']}" for row in without_pitches]
    problems += [f"no game {row['game_pk']}" for row in without_game]
    if not problems and not _has_finished_game(warehouse, tables):
        return CheckResult("game_coverage", Status.WARNED, "no finished games in these dates")
    return _failed_if("game_coverage", problems, "games missing on one side")


def _has_finished_game(warehouse: Warehouse, tables: Mapping[str, str]) -> bool:
    [row] = warehouse.query(
        f"select count(*) as n from {tables['games']} where status_code = '{COMPLETED}'"
    )
    return bool(row["n"])


def _check_game_completeness(
    manifest: Manifest, warehouse: Warehouse, tables: Mapping[str, str]
) -> CheckResult:
    """A finished game should have every pitch, and agree with MLB's line score.

    An at-bat that ended before a pitch has a number but no rows, so it is not missing. The same
    goes for a last half-inning that was called off before a pitch.
    At-bats missing from the end of the last half-inning go unnoticed if they had no hit or run.
    """
    hits = ", ".join(f"'{event}'" for event in HIT_EVENTS)
    rows = warehouse.query(f"""
        with at_bats as (
            select
                game_pk,
                at_bat_number,
                case when count(*) = max(pitch_number) then 0 else 1 end as is_short,
                max({_half_innings("inning", "inning_topbot")}) as half_innings,
                sum(case when inning_topbot = 'Top' and events in ({hits}) then 1 else 0 end)
                    as away_hits,
                sum(case when inning_topbot = 'Bot' and events in ({hits}) then 1 else 0 end)
                    as home_hits,
                max(post_away_score) as away_score,
                max(post_home_score) as home_score
            from {tables["statcast"]}
            group by game_pk, at_bat_number
        ),
        played as (
            select
                game_pk,
                count(*) as at_bats,
                max(at_bat_number) as last_at_bat,
                sum(is_short) as short_at_bats,
                max(half_innings) as half_innings,
                sum(away_hits) as away_hits,
                sum(home_hits) as home_hits,
                max(away_score) as away_score,
                max(home_score) as home_score
            from at_bats
            group by game_pk
        )
        select
            g.game_type,
            p.*,
            {_half_innings("g.last_inning", "g.last_half")} as final_half_innings,
            g.away_hits as final_away_hits,
            g.home_hits as final_home_hits,
            g.away_score as final_away_score,
            g.home_score as final_home_score
        from played as p
        inner join {tables["games"]} as g on g.game_pk = p.game_pk
        where g.status_code = '{COMPLETED}'
    """)
    without_pitches: dict[int, set[int]] = {}
    for game_pk, at_bat_number in manifest.at_bats_without_pitches:
        without_pitches.setdefault(game_pk, set()).add(at_bat_number)
    accepted, blocking = [], []
    for row in rows:
        game_pk = row["game_pk"]
        gaps = _describe_gaps(row, without_pitches.get(game_pk, set()))
        if not gaps:
            continue
        reviewed = ACCEPTED_GAPS.get(game_pk)
        if reviewed and reviewed.gaps == gaps:
            accepted.append(f"game {game_pk} has {gaps} ({reviewed.reason})")
        elif row["game_type"] in PRESEASON:
            accepted.append(f"game {game_pk} has {gaps}")
        else:
            blocking.append(f"game {game_pk} has {gaps}")
    return _result(
        "game_completeness",
        Status.FAILED if blocking else Status.WARNED,
        blocking or accepted,
        "incomplete games",
    )


def _half_innings(inning: str, half: str) -> str:
    """SQL for how many half-innings have been reached, or null if either value is missing."""
    return f"(2 * {inning} - case {half} when 'Top' then 1 when 'Bot' then 0 end)"


def _describe_gaps(row: dict[str, Any], without_pitches: set[int]) -> str:
    gaps = []
    last = row["last_at_bat"]
    expected_at_bats = last - sum(at_bat < last for at_bat in without_pitches)
    if row["at_bats"] != expected_at_bats:
        gaps.append(f"{row['at_bats']} of {expected_at_bats} at-bats")
    if row["short_at_bats"]:
        gaps.append(f"{row['short_at_bats']} at-bats short of pitches")
    # The line score is one half-inning ahead if the game was called off before its first pitch.
    called_off = 1 if last + 1 in without_pitches else 0
    half_innings, final = row["half_innings"], row["final_half_innings"]
    if final is None or half_innings not in (final, final - called_off):
        gaps.append(f"{half_innings} of {final} half-innings")
    for what in ("hits", "score"):
        found = (row[f"away_{what}"], row[f"home_{what}"])
        official = (row[f"final_away_{what}"], row[f"final_home_{what}"])
        if None in official or found != official:
            gaps.append(f"{what} {found[0]}-{found[1]} instead of {official[0]}-{official[1]}")
    return ", ".join(gaps)


def _check_plate_appearances(warehouse: Warehouse, tables: Mapping[str, str]) -> CheckResult:
    """An at-bat should have one result, on its last pitch.

    The last at-bat of a half-inning may have none, because a runner put out on the bases can end
    the inning before the batter finishes. A pitch that hits the batter is a result by itself, and
    Savant has left the result out once.
    """
    has_result = "events is not null or description = 'hit_by_pitch'"
    rows = warehouse.query(f"""
        with at_bats as (
            select
                game_type,
                game_pk,
                inning,
                inning_topbot,
                at_bat_number,
                count(case when {has_result} then 1 end) as results,
                max(pitch_number) as last_pitch,
                max(case when {has_result} then pitch_number end) as result_pitch
            from {tables["statcast"]}
            group by game_type, game_pk, inning, inning_topbot, at_bat_number
        ),
        in_half_innings as (
            select
                at_bats.*,
                max(at_bat_number) over (
                    partition by game_pk, inning, inning_topbot
                ) as last_at_bat
            from at_bats
        )
        select game_type, game_pk, at_bat_number
        from in_half_innings
        where results > 1
            or result_pitch != last_pitch
            or (results = 0 and at_bat_number != last_at_bat)
    """)
    blocking = [row for row in rows if row["game_type"] not in PRESEASON]
    return _result(
        "terminal_plate_appearance",
        Status.FAILED if blocking else Status.WARNED,
        [_describe(row) for row in blocking or rows],
        "plate appearances without one final result",
    )


def _check_references(warehouse: Warehouse, tables: Mapping[str, str]) -> CheckResult:
    players = " union all ".join(
        f"select {column} as id from {tables['statcast']}" for column in PLAYER_COLUMNS
    )
    missing_players = warehouse.query(f"""
        select distinct p.id
        from ({players}) as p
        left join {tables["players"]} as r on r.player_id = p.id
        where p.id is not null and r.player_id is null
    """)
    missing_teams = warehouse.query(f"""
        select distinct g.id, g.season
        from (
            select away_team_id as id, season from {tables["games"]}
            union all
            select home_team_id as id, season from {tables["games"]}
        ) as g
        left join {tables["teams"]} as r on r.team_id = g.id and r.season = g.season
        where r.team_id is null
    """)
    missing_venues = warehouse.query(f"""
        select distinct g.venue_id as id
        from {tables["games"]} as g
        left join {tables["venues"]} as r on r.venue_id = g.venue_id
        where g.venue_id is not null and r.venue_id is null
    """)
    problems = [
        *(f"player {row['id']}" for row in missing_players),
        *(f"team {row['id']} in {row['season']}" for row in missing_teams),
        *(f"venue {row['id']}" for row in missing_venues),
    ]
    return _failed_if("reference_coverage", problems, "references not found")


def _check_game_types(warehouse: Warehouse, tables: Mapping[str, str]) -> CheckResult:
    known = ", ".join(f"'{code}'" for code in GAME_TYPES)
    rows = warehouse.query(
        f"select distinct game_type from {tables['statcast']} where game_type not in ({known})"
    )
    return _result("game_types", Status.WARNED, [row["game_type"] for row in rows], "new types")


def _failed_if(name: str, problems: list[str], meaning: str) -> CheckResult:
    return _result(name, Status.FAILED, problems, meaning)


def _result(name: str, status: Status, problems: list[str], meaning: str) -> CheckResult:
    """Pass when there are no problems. Otherwise count them and show the first few."""
    if not problems:
        return CheckResult(name, Status.PASSED)
    shown = "; ".join(sorted(problems)[:EXAMPLES])
    more = "; ..." if len(problems) > EXAMPLES else ""
    return CheckResult(name, status, f"{len(problems)} {meaning}: {shown}{more}")


def _describe(row: dict[str, Any]) -> str:
    return " ".join(f"{column}={value}" for column, value in row.items())
