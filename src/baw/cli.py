"""Command line entry point for manual warehouse operations."""

from __future__ import annotations

import os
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

app = typer.Typer(no_args_is_help=True, add_completion=False)

TargetOption = Annotated[Target, typer.Option(help="Which GCP project to use.")]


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
