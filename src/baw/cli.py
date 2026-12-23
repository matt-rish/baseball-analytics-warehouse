"""Command line entry point for manual warehouse operations."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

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

# Plain error messages, so long paths are not broken across the lines of a box.
app = typer.Typer(no_args_is_help=True, add_completion=False, rich_markup_mode=None)

TargetOption = Annotated[Target, typer.Option(help="Which GCP project to use.")]
DayOption = Annotated[datetime, typer.Option(formats=["%Y-%m-%d"])]


@app.callback()
def main() -> None:
    """Load, reconcile and replay the baseball analytics warehouse."""


@app.command()
def config(target: TargetOption = Target.DEV) -> None:
    """Show the resolved settings for a target."""
    try:
        settings = Settings.from_env(os.environ, target)
    except ConfigError as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(code=1) from error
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
    from baw.sources import HttpClient, MlbStats, Savant, SourceError
    from baw.store import LocalStore, ObjectExistsError

    now = datetime.now(UTC)
    http = HttpClient()
    store = LocalStore(output)
    try:
        manifest = run_extract(
            start.date(),
            end.date(),
            run_id=new_run_id(start.date(), end.date(), now),
            created_at=now,
            savant=Savant(http),
            mlb=MlbStats(http),
            store=store,
        )
    except (SourceError, ObjectExistsError, OSError, ValueError) as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(code=1) from error

    typer.echo(f"manifest: {store.uri(manifest.path_for(manifest.run_id))}")
    for entity in ("statcast", "games", "teams", "players", "venues"):
        typer.echo(f"{entity + ':':<10}{manifest.rows(entity)} rows")
    for warning in manifest.warnings:
        typer.echo(f"warning: {warning}")
