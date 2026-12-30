import csv
import io

import pandas as pd
import pytest
from fakes import SAVANT_CSV
from pybaseball.datasources.statcast import get_statcast_data_from_csv

from baw.contracts import (
    STATCAST_SCHEMA,
    DuplicatePitchError,
    SchemaContractError,
    coerce_statcast,
    schema_fingerprint,
)


@pytest.fixture
def pitches() -> pd.DataFrame:
    """Real pitches from one game on 2026-04-01, including an intentional walk."""
    return get_statcast_data_from_csv(SAVANT_CSV)


def test_schema_matches_the_real_savant_header() -> None:
    header = next(csv.reader(io.StringIO(SAVANT_CSV)))

    assert len(header) == 119
    assert STATCAST_SCHEMA.names == header


def test_real_pitches_fit_the_schema(pitches: pd.DataFrame) -> None:
    batch = coerce_statcast(pitches)

    assert batch.table.schema.equals(STATCAST_SCHEMA)
    assert batch.table.num_rows == len(pitches)
    assert batch.new_columns == ()
    assert batch.missing_columns == ()


def test_pitches_are_sorted_by_key(pitches: pd.DataFrame) -> None:
    expected = coerce_statcast(pitches).table
    keys = expected.select(["at_bat_number", "pitch_number"]).to_pylist()

    assert keys == sorted(keys, key=lambda key: (key["at_bat_number"], key["pitch_number"]))
    assert coerce_statcast(pitches.iloc[::-1]).table.equals(expected)


def test_automatic_balls_have_no_pitch_type(pitches: pd.DataFrame) -> None:
    rows = coerce_statcast(pitches).table.to_pylist()

    automatic = [row for row in rows if row["description"] == "automatic_ball"]
    assert len(automatic) == 4
    assert {row["pitch_type"] for row in automatic} == {None}


def test_missing_required_column_fails(pitches: pd.DataFrame) -> None:
    with pytest.raises(SchemaContractError, match="missing required columns: batter"):
        coerce_statcast(pitches.drop(columns="batter"))


def test_missing_optional_column_is_left_empty(pitches: pd.DataFrame) -> None:
    batch = coerce_statcast(pitches.drop(columns="bat_speed"))

    assert batch.missing_columns == ("bat_speed",)
    assert batch.table.schema.equals(STATCAST_SCHEMA)
    assert batch.table.column("bat_speed").null_count == len(pitches)


def test_new_column_is_kept_as_text(pitches: pd.DataFrame) -> None:
    batch = coerce_statcast(pitches.assign(future_metric=1.5))

    assert batch.new_columns == ("future_metric",)
    assert batch.table.schema.names == [*STATCAST_SCHEMA.names, "future_metric"]
    assert set(batch.table.column("future_metric").to_pylist()) == {"1.5"}


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("batter", "not a number"),
        ("balls", 1.5),
        ("game_pk", 2**70),
        ("release_speed", "fast"),
        ("game_date", "yesterday"),
    ],
)
def test_value_of_the_wrong_type_fails(pitches: pd.DataFrame, column: str, value: object) -> None:
    with pytest.raises(SchemaContractError, match=f"{column} is not"):
        coerce_statcast(pitches.assign(**{column: value}))


def test_empty_required_value_fails(pitches: pd.DataFrame) -> None:
    with pytest.raises(SchemaContractError, match="missing values in: description"):
        coerce_statcast(pitches.assign(description=None))


def test_repeated_pitch_fails(pitches: pd.DataFrame) -> None:
    with pytest.raises(DuplicatePitchError, match="1 rows repeat a pitch key"):
        coerce_statcast(pd.concat([pitches, pitches.head(1)]))


def test_fingerprint_changes_with_the_schema() -> None:
    fingerprint = schema_fingerprint(STATCAST_SCHEMA)

    assert fingerprint == schema_fingerprint(STATCAST_SCHEMA)
    assert fingerprint != schema_fingerprint(STATCAST_SCHEMA.remove(0))
