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
