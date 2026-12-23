from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from google.api_core.exceptions import ServiceUnavailable
from google.auth.exceptions import DefaultCredentialsError
from typer.testing import CliRunner

from baw.cli import app
from baw.config import Target
from baw.metrics import Comparison
from baw.ops import Operation, RunRecord, RunStatus
from baw.reconcile import CheckResult, Status
from baw.service import Freshness, RunError, Skipped
from baw.store import ObjectMissingError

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


class StubPipeline:
    """Returns prepared results, so commands can be tested without a warehouse."""

    def __init__(self, **results: Any) -> None:
        self._results = results

    def __getattr__(self, name: str) -> Any:
        def call(*args: object, **options: object) -> Any:
            result = self._results[name]
            if callable(result):
                return result(*args, **options)
            if isinstance(result, Exception):
                raise result
            return result

        return call


def use(monkeypatch: pytest.MonkeyPatch, **results: Any) -> list[Target]:
    """Replace the pipeline, and return a list that collects the targets asked for."""
    targets: list[Target] = []

    def pipeline(target: Target) -> StubPipeline:
        targets.append(target)
        return StubPipeline(**results)

    monkeypatch.setattr("baw.cli._pipeline", pipeline)
    return targets


RECORD = RunRecord(
    run_id="run_one",
    operation=Operation.BACKFILL,
    status=RunStatus.PUBLISHED,
    start_date=date(2026, 4, 1),
    end_date=date(2026, 4, 30),
    manifest_uri="gs://example/manifest.json",
    pitches=120_000,
    dates_changed=30,
    detail="",
    recorded_at=datetime(2026, 12, 22, tzinfo=UTC),
)


COMMANDS = {
    "backfill": ["--start", "2026-04-01", "--end", "2026-04-30"],
    "replay": ["--run-id", "run_one"],
    "reconcile": ["--run-id", "run_one"],
    "freshness": [],
}


def test_replaced_references_are_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    use(monkeypatch, replay=replace(RECORD, detail="references updated: 1 venues"))

    result = runner.invoke(app, ["replay", "--run-id", "run_one"])

    assert result.stdout.endswith("30 dates changed, references updated: 1 venues\n")


def test_unknown_run_is_explained(monkeypatch: pytest.MonkeyPatch) -> None:
    use(monkeypatch, replay=ObjectMissingError("gs://example/runs/x/manifest.json"))

    result = runner.invoke(app, ["replay", "--run-id", "x"])

    assert result.stderr == "Error: nothing is stored at gs://example/runs/x/manifest.json\n"


@pytest.mark.parametrize("command", COMMANDS)
def test_missing_credentials_are_reported_plainly(
    monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    def unavailable(target: Target) -> None:
        raise DefaultCredentialsError("no credentials")

    monkeypatch.setattr("baw.cli._pipeline", unavailable)

    result = runner.invoke(app, [command, *COMMANDS[command]])

    assert (result.exit_code, result.stderr) == (1, "Error: no credentials\n")


def test_backfill_shows_each_month(monkeypatch: pytest.MonkeyPatch) -> None:
    use(monkeypatch, backfill=[RECORD])

    result = runner.invoke(app, ["backfill", "--start", "2026-04-01", "--end", "2026-04-30"])

    assert result.exit_code == 0
    assert "run_one: published, 2026-04-01 to 2026-04-30, 120000 pitches" in result.stdout


@pytest.mark.parametrize("command", COMMANDS)
@pytest.mark.parametrize(
    "error",
    [
        RunError("no\nanswer"),
        ObjectMissingError("no answer"),
        ServiceUnavailable("no answer"),
        DefaultCredentialsError("no\n  answer"),
    ],
    ids=["run", "storage", "google", "credentials"],
)
def test_every_failure_is_one_plain_line(
    monkeypatch: pytest.MonkeyPatch, command: str, error: Exception
) -> None:
    use(monkeypatch, **{command: error})

    result = runner.invoke(app, [command, *COMMANDS[command]])

    assert result.exit_code == 1
    assert result.stderr.startswith("Error: ")
    assert result.stderr.endswith("no answer\n")
    assert result.stderr.count("\n") == 1


@pytest.mark.parametrize("command", COMMANDS)
def test_commands_use_dev_unless_told_otherwise(
    monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    results = {
        "backfill": [RECORD],
        "replay": RECORD,
        "reconcile": [],
        "freshness": Freshness(date(2026, 10, 28), 1),
    }
    targets = use(monkeypatch, **results)

    for extra in ([], ["--target", "prod"], ["--target", "dev"]):
        assert runner.invoke(app, [command, *COMMANDS[command], *extra]).exit_code == 0

    assert targets == [Target.DEV, Target.PROD, Target.DEV]


def test_backfill_passes_on_its_options(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = []

    def backfill(start: date, end: date, *, again: bool) -> list[Skipped]:
        asked.append((start, end, again))
        return [Skipped(start, end)]

    use(monkeypatch, backfill=backfill)

    result = runner.invoke(app, ["backfill", *COMMANDS["backfill"]])
    runner.invoke(app, ["backfill", *COMMANDS["backfill"], "--again"])

    assert asked == [
        (date(2026, 4, 1), date(2026, 4, 30), False),
        (date(2026, 4, 1), date(2026, 4, 30), True),
    ]
    assert "2026-04-01 to 2026-04-30: accepted before, skipped" in result.stdout


@pytest.mark.parametrize(("status", "exit_code"), [(Status.WARNED, 0), (Status.FAILED, 1)])
def test_reconcile_fails_only_on_blocking_checks(
    monkeypatch: pytest.MonkeyPatch, status: Status, exit_code: int
) -> None:
    use(monkeypatch, reconcile=[CheckResult("game_types", status, "1 new types: X")])

    result = runner.invoke(app, ["reconcile", "--run-id", "run_one"])

    assert result.exit_code == exit_code
    assert "game_types" in result.stdout


@pytest.mark.parametrize(
    ("through_date", "exit_code"), [(date(2026, 10, 28), 0), (date(2026, 10, 27), 1), (None, 1)]
)
def test_freshness_fails_until_the_snapshot_is_complete(
    monkeypatch: pytest.MonkeyPatch, through_date: date | None, exit_code: int
) -> None:
    use(monkeypatch, freshness=Freshness(through_date, 16))

    result = runner.invoke(app, ["freshness"])

    assert result.exit_code == exit_code
    assert f"through date: {through_date}" in result.stdout


@pytest.mark.parametrize(("differences", "exit_code"), [((), 0), (("1: 0.5 instead of 0.4",), 1)])
def test_metrics_fail_when_one_differs(
    monkeypatch: pytest.MonkeyPatch, differences: tuple[str, ...], exit_code: int
) -> None:
    comparisons = [
        Comparison("whiff_rate", "2026 season, mart", 868, differences),
        Comparison("ops", "2026 season, mart", 662, ()),
    ]
    monkeypatch.setattr("baw.cli._warehouse", lambda target: None)
    monkeypatch.setattr("baw.metrics.check_metrics", lambda warehouse: comparisons)

    result = runner.invoke(app, ["metrics"])

    assert result.exit_code == exit_code
    assert "whiff_rate" in result.stdout
    assert "ops" in result.stdout


def test_cloud_commands_need_a_project(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GCP_PROJECT_PROD", raising=False)

    result = runner.invoke(app, ["freshness", "--target", "prod"])

    assert result.exit_code == 1
    assert "GCP_PROJECT_PROD is not set" in result.stderr
