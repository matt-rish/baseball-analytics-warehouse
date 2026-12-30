"""The pinned Statcast source schema and the rules for reading data into it."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import NamedTuple

import pandas as pd
import pyarrow as pa

STRING = pa.string()
DATE = pa.date32()
FLOAT = pa.float64()
INT = pa.int64()


class SourceField(NamedTuple):
    name: str
    type: pa.DataType
    required: bool
    nullable: bool


def _required(name: str, type_: pa.DataType, *, nullable: bool = False) -> SourceField:
    return SourceField(name, type_, required=True, nullable=nullable)


def _optional(name: str, type_: pa.DataType) -> SourceField:
    return SourceField(name, type_, required=False, nullable=True)


# In the order Baseball Savant exports them. A required column must be present in the source.
STATCAST_FIELDS: tuple[SourceField, ...] = (
    _required("pitch_type", STRING, nullable=True),
    _required("game_date", DATE),
    _required("release_speed", FLOAT, nullable=True),
    _optional("release_pos_x", FLOAT),
    _optional("release_pos_z", FLOAT),
    _optional("player_name", STRING),
    _required("batter", INT),
    _required("pitcher", INT),
    _required("events", STRING, nullable=True),
    _required("description", STRING),
    _optional("spin_dir", FLOAT),
    _optional("spin_rate_deprecated", FLOAT),
    _optional("break_angle_deprecated", FLOAT),
    _optional("break_length_deprecated", FLOAT),
    _required("zone", INT, nullable=True),
    _optional("des", STRING),
    _required("game_type", STRING),
    _required("stand", STRING),
    _required("p_throws", STRING),
    _required("home_team", STRING),
    _required("away_team", STRING),
    _required("type", STRING),
    _optional("hit_location", INT),
    _required("bb_type", STRING, nullable=True),
    _required("balls", INT),
    _required("strikes", INT),
    _required("game_year", INT),
    _optional("pfx_x", FLOAT),
    _optional("pfx_z", FLOAT),
    _optional("plate_x", FLOAT),
    _optional("plate_z", FLOAT),
    _optional("on_3b", INT),
    _optional("on_2b", INT),
    _optional("on_1b", INT),
    _required("outs_when_up", INT),
    _required("inning", INT),
    _required("inning_topbot", STRING),
    _optional("hc_x", FLOAT),
    _optional("hc_y", FLOAT),
    _optional("tfs_deprecated", FLOAT),
    _optional("tfs_zulu_deprecated", STRING),
    _optional("umpire", STRING),
    _optional("sv_id", STRING),
    _optional("vx0", FLOAT),
    _optional("vy0", FLOAT),
    _optional("vz0", FLOAT),
    _optional("ax", FLOAT),
    _optional("ay", FLOAT),
    _optional("az", FLOAT),
    _optional("sz_top", FLOAT),
    _optional("sz_bot", FLOAT),
    _optional("hit_distance_sc", FLOAT),
    _required("launch_speed", FLOAT, nullable=True),
    _optional("launch_angle", FLOAT),
    _optional("effective_speed", FLOAT),
    _optional("release_spin_rate", FLOAT),
    _optional("release_extension", FLOAT),
    _required("game_pk", INT),
    _optional("fielder_2", INT),
    _optional("fielder_3", INT),
    _optional("fielder_4", INT),
    _optional("fielder_5", INT),
    _optional("fielder_6", INT),
    _optional("fielder_7", INT),
    _optional("fielder_8", INT),
    _optional("fielder_9", INT),
    _optional("release_pos_y", FLOAT),
    _optional("estimated_ba_using_speedangle", FLOAT),
    _optional("estimated_woba_using_speedangle", FLOAT),
    _optional("woba_value", FLOAT),
    _optional("woba_denom", FLOAT),
    _optional("babip_value", FLOAT),
    _optional("iso_value", FLOAT),
    _optional("launch_speed_angle", INT),
    _required("at_bat_number", INT),
    _required("pitch_number", INT),
    _optional("pitch_name", STRING),
    _optional("home_score", INT),
    _optional("away_score", INT),
    _optional("bat_score", INT),
    _optional("fld_score", INT),
    _optional("post_away_score", INT),
    _optional("post_home_score", INT),
    _optional("post_bat_score", INT),
    _optional("post_fld_score", INT),
    _optional("if_fielding_alignment", STRING),
    _optional("of_fielding_alignment", STRING),
    _optional("spin_axis", FLOAT),
    _optional("delta_home_win_exp", FLOAT),
    _optional("delta_run_exp", FLOAT),
    _optional("bat_speed", FLOAT),
    _optional("swing_length", FLOAT),
    _optional("miss_distance", FLOAT),
    _optional("estimated_slg_using_speedangle", FLOAT),
    _optional("delta_pitcher_run_exp", FLOAT),
    _optional("hyper_speed", FLOAT),
    _optional("home_score_diff", INT),
    _optional("bat_score_diff", INT),
    _optional("home_win_exp", FLOAT),
    _optional("bat_win_exp", FLOAT),
    _optional("age_pit_legacy", FLOAT),
    _optional("age_bat_legacy", FLOAT),
    _optional("age_pit", FLOAT),
    _optional("age_bat", FLOAT),
    _optional("n_thruorder_pitcher", INT),
    _optional("n_priorpa_thisgame_player_at_bat", INT),
    _optional("pitcher_days_since_prev_game", INT),
    _optional("batter_days_since_prev_game", INT),
    _optional("pitcher_days_until_next_game", INT),
    _optional("batter_days_until_next_game", INT),
    _optional("api_break_z_with_gravity", FLOAT),
    _optional("api_break_x_arm", FLOAT),
    _optional("api_break_x_batter_in", FLOAT),
    _optional("arm_angle", FLOAT),
    _optional("attack_angle", FLOAT),
    _optional("attack_direction", FLOAT),
    _optional("swing_path_tilt", FLOAT),
    _optional("intercept_ball_minus_batter_pos_x_inches", FLOAT),
    _optional("intercept_ball_minus_batter_pos_y_inches", FLOAT),
)

STATCAST_SCHEMA = pa.schema(
    [pa.field(field.name, field.type, nullable=field.nullable) for field in STATCAST_FIELDS]
)

PITCH_KEY = ("game_pk", "at_bat_number", "pitch_number")

PLAYER_COLUMNS = (
    "batter",
    "pitcher",
    *(f"fielder_{position}" for position in range(2, 10)),
    *(f"on_{base}" for base in ("1b", "2b", "3b")),
)
"""Every column that holds a player ID."""


class SchemaContractError(ValueError):
    """Raised when source data cannot be read into its pinned schema."""


class DuplicatePitchError(ValueError):
    """Raised when two rows share a pitch key."""


@dataclass(frozen=True, slots=True)
class StatcastBatch:
    """Pitches in the pinned schema, followed by any new source columns as strings."""

    table: pa.Table
    new_columns: tuple[str, ...]
    missing_columns: tuple[str, ...]


def coerce_statcast(frame: pd.DataFrame) -> StatcastBatch:
    pinned = [field.name for field in STATCAST_FIELDS]
    absent = [field for field in STATCAST_FIELDS if field.name not in frame.columns]
    missing_required = [field.name for field in absent if field.required]
    if missing_required:
        raise SchemaContractError(f"missing required columns: {', '.join(missing_required)}")

    new_columns = tuple(sorted(set(frame.columns) - set(pinned)))
    schema = STATCAST_SCHEMA
    for name in new_columns:
        schema = schema.append(pa.field(name, STRING))

    columns = [
        _read_column(frame[field.name], field)
        if field.name in frame.columns
        else pa.nulls(len(frame), field.type)
        for field in schema
    ]
    table = pa.table(columns, schema=schema).sort_by([(name, "ascending") for name in PITCH_KEY])
    _reject_nulls(table)
    _reject_duplicate_pitches(table)
    return StatcastBatch(table, new_columns, tuple(field.name for field in absent))


def schema_fingerprint(schema: pa.Schema) -> str:
    """Identify a schema by its column names, types and order."""
    described = "\n".join(f"{field.name}:{field.type}:{field.nullable}" for field in schema)
    return hashlib.sha256(described.encode()).hexdigest()


def _read_column(values: pd.Series, field: pa.Field) -> pa.Array:
    try:
        return pa.array(values, from_pandas=True).cast(field.type)
    except (pa.ArrowException, OverflowError) as error:
        raise SchemaContractError(f"{field.name} is not {field.type}: {error}") from error


def _reject_nulls(table: pa.Table) -> None:
    empty = [
        field.name
        for field in table.schema
        if not field.nullable and table.column(field.name).null_count
    ]
    if empty:
        raise SchemaContractError(f"missing values in: {', '.join(empty)}")


def _reject_duplicate_pitches(table: pa.Table) -> None:
    keys = table.select(PITCH_KEY)
    duplicates = keys.num_rows - keys.group_by(PITCH_KEY).aggregate([]).num_rows
    if duplicates:
        raise DuplicatePitchError(f"{duplicates} rows repeat a pitch key")
