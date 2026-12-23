from pathlib import Path

import pytest
from typer.testing import CliRunner

from baw.cli import app

runner = CliRunner()


def test_config_shows_the_dev_project_by_default() -> None:
    result = runner.invoke(app, ["config"], env={"GCP_PROJECT_DEV": "example-dev"})

    assert result.exit_code == 0
    assert "example-dev" in result.stdout
    assert "2026-10-28" in result.stdout


def test_config_fails_clearly_when_the_target_has_no_project() -> None:
    result = runner.invoke(
        app,
        ["config", "--target", "prod"],
        env={"GCP_PROJECT_DEV": "example-dev", "GCP_PROJECT_PROD": None},
    )

    assert result.exit_code == 1
    assert "GCP_PROJECT_PROD is not set" in result.stderr


def test_extract_rejects_an_output_that_is_a_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    # At this length, an error drawn in an 80-column box breaks in the middle of the message.
    name = "f" * 67
    Path(name).touch()

    result = runner.invoke(
        app, ["extract", "--start", "2026-04-01", "--end", "2026-04-01", "--output", name]
    )

    assert result.exit_code == 2
    assert f"'{name}' is a file" in result.stderr


def test_extract_reports_a_file_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object, **options: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("baw.extract.extract", fail)

    result = runner.invoke(
        app,
        ["extract", "--start", "2026-04-01", "--end", "2026-04-01", "--output", str(tmp_path)],
    )

    assert result.exit_code == 1
    assert "Error: disk full" in result.stderr


def test_extract_rejects_a_backwards_range(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        ["extract", "--start", "2026-04-02", "--end", "2026-04-01", "--output", str(tmp_path)],
    )

    assert result.exit_code == 1
    assert "start 2026-04-02 is after end 2026-04-01" in result.stderr
