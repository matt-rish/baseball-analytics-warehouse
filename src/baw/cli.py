"""Command line entry point for manual warehouse operations."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, NoReturn

import typer

from baw.config import (
    LOCATION,
    SEASONS,
    SNAPSHOT_THROUGH_DATE,
    ConfigError,
    Dataset,
    Settings,
    Target,
)

if TYPE_CHECKING:
    from baw.ops import RunRecord
    from baw.service import Pipeline, Skipped
    from baw.warehouse import BigQueryWarehouse

# Plain error messages, so long paths are not broken across the lines of a box.
app = typer.Typer(no_args_is_help=True, add_completion=False, rich_markup_mode=None)

TargetOption = Annotated[Target, typer.Option(help="Which GCP project to use.")]
DayOption = Annotated[datetime, typer.Option(formats=["%Y-%m-%d"])]
RunOption = Annotated[str, typer.Option(help="The run to use, as shown by backfill.")]


@app.callback()
def main() -> None:
    """Load, reconcile and replay the baseball analytics warehouse."""


@app.command()
def config(target: TargetOption = Target.DEV) -> None:
    """Show the resolved settings for a target."""
    settings = _settings(target)
    typer.echo(f"target:       {settings.target}")
    typer.echo(f"project:      {settings.gcp_project}")
    typer.echo(f"bucket:       {settings.gcs_bucket}")
    typer.echo(f"location:     {LOCATION}")
    typer.echo(f"datasets:     {', '.join(Dataset)}")
    typer.echo(f"seasons:      {SEASONS[0]}-{SEASONS[-1]}")
    typer.echo(f"through date: {SNAPSHOT_THROUGH_DATE}")


@app.command()
def extract(
    start: DayOption,
    end: DayOption,
    output: Annotated[Path, typer.Option(file_okay=False, help="Folder for the extracted files.")],
) -> None:
    """Extract a date range to local Parquet files."""
    # Imported here because the source clients load slowly and other commands do not need them.
    from baw.extract import extract as run_extract
    from baw.extract import new_run_id
    from baw.sources import HttpClient, MlbStats, Savant
    from baw.store import LocalStore

    now = datetime.now(UTC)
    http = HttpClient()
    store = LocalStore(output)
    with _plain_errors():
        manifest = run_extract(
            start.date(),
            end.date(),
            run_id=new_run_id(start.date(), end.date(), now),
            created_at=now,
            savant=Savant(http),
            mlb=MlbStats(http),
            store=store,
        )

    typer.echo(f"manifest: {store.uri(manifest.path_for(manifest.run_id))}")
    for entity in ("statcast", "games", "teams", "players", "venues"):
        typer.echo(f"{entity + ':':<10}{manifest.rows(entity)} rows")
    for warning in manifest.warnings:
        typer.echo(f"warning: {warning}")


@app.command()
def backfill(
    start: DayOption,
    end: DayOption,
    target: TargetOption = Target.DEV,
    again: Annotated[bool, typer.Option(help="Repeat ranges that were accepted before.")] = False,
) -> None:
    """Extract, check and publish a date range, one month at a time."""
    with _plain_errors():
        for outcome in _pipeline(target).backfill(start.date(), end.date(), again=again):
            _show(outcome)


@app.command()
def replay(run_id: RunOption, target: TargetOption = Target.DEV) -> None:
    """Publish a stored run again, without asking the sources for anything."""
    with _plain_errors():
        _show(_pipeline(target).replay(run_id))


@app.command()
def reconcile(run_id: RunOption, target: TargetOption = Target.DEV) -> None:
    """Check a stored run, without publishing it."""
    from baw.reconcile import Status

    with _plain_errors():
        results = _pipeline(target).reconcile(run_id)
    for result in results:
        typer.echo(f"{result.status:<8}{result.name:<28}{result.detail}".rstrip())
    if any(result.status is Status.FAILED for result in results):
        raise typer.Exit(code=1)


@app.command()
def freshness(target: TargetOption = Target.DEV) -> None:
    """Show the last published date, and fail if it is before the end of the snapshot."""
    with _plain_errors():
        state = _pipeline(target).freshness()
    typer.echo(f"through date: {state.through_date}")
    typer.echo(f"expected:     {SNAPSHOT_THROUGH_DATE}")
    typer.echo(f"pitches:      {state.pitches}")
    if not state.is_complete:
        raise typer.Exit(code=1)


@app.command()
def metrics(target: TargetOption = Target.DEV) -> None:
    """Compare every metric of the catalog with independent queries on the raw data."""
    from baw.metrics import check_metrics, describe

    with _plain_errors():
        comparisons = check_metrics(_warehouse(target))
    for comparison in comparisons:
        typer.echo(describe(comparison))
    if not all(comparison.passed for comparison in comparisons):
        raise typer.Exit(code=1)


@contextmanager
def _plain_errors() -> Iterator[None]:
    """Turn a failure that is not a bug into one line and exit code 1."""
    from google.api_core.exceptions import GoogleAPIError
    from google.auth.exceptions import GoogleAuthError

    from baw.service import RunError
    from baw.sources import SourceError
    from baw.store import ObjectExistsError, ObjectMissingError

    try:
        yield
    except ObjectMissingError as error:
        _fail(f"nothing is stored at {error}")
    except (
        RunError,
        SourceError,
        ObjectExistsError,
        GoogleAPIError,
        GoogleAuthError,
        OSError,
        ValueError,
    ) as error:
        _fail(str(error))


def _settings(target: Target) -> Settings:
    try:
        return Settings.from_env(os.environ, target)
    except ConfigError as error:
        _fail(str(error))


def _warehouse(target: Target) -> BigQueryWarehouse:
    settings = _settings(target)

    from baw.warehouse import BigQueryWarehouse

    return BigQueryWarehouse.for_project(settings.gcp_project)


def _pipeline(target: Target) -> Pipeline:
    settings = _settings(target)

    from google.cloud import storage

    from baw.service import Pipeline
    from baw.sources import HttpClient, MlbStats, Savant
    from baw.store import GcsStore

    http = HttpClient()
    bucket = storage.Client(project=settings.gcp_project).bucket(settings.gcs_bucket)
    return Pipeline(
        store=GcsStore(bucket),
        warehouse=_warehouse(target),
        savant=Savant(http),
        mlb=MlbStats(http),
    )


def _show(outcome: RunRecord | Skipped) -> None:
    from baw.ops import RunRecord

    dates = f"{outcome.start_date} to {outcome.end_date}"
    if isinstance(outcome, RunRecord):
        detail = f", {outcome.detail}" if outcome.detail else ""
        typer.echo(
            f"{outcome.run_id}: {outcome.status}, {dates}, "
            f"{outcome.pitches} pitches, {outcome.dates_changed} dates changed{detail}"
        )
    else:
        typer.echo(f"{dates}: accepted before, skipped (--again extracts it again)")


def _fail(message: str) -> NoReturn:
    typer.echo(f"Error: {' '.join(message.split())}", err=True)
    raise typer.Exit(code=1)
