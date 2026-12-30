"""Keeps the documentation in step with the code: its commands, links, tables and metrics."""

import json
import re
import shlex
from pathlib import Path

import pytest
import typer
from test_dbt_project import run_dbt

from baw.cli import app
from baw.metrics import load_catalog

ROOT = Path(__file__).parents[2]
DOCS = ["README.md", "models/README.md", "analyses/README.md", "docs/rebuild.md"]


def commands(text: str) -> list[list[str]]:
    """Return the words of each command in the bash blocks of a document."""
    blocks = re.findall(r"```bash\n(.*?)```", text, re.DOTALL)
    lines = "\n".join(blocks).replace("\\\n", " ").splitlines()
    return [words for line in lines if (words := shlex.split(line, comments=True))]


def table(document: str, heading: str) -> list[list[str]]:
    """Return the cells of the first table under a heading, without its header."""
    section = (ROOT / document).read_text().split(f"\n## {heading}\n")[1].split("\n## ")[0]
    rows = [line for line in section.splitlines() if line.startswith("|")][2:]
    return [[cell.strip() for cell in row.strip("|").split("|")] for row in rows]


@pytest.mark.parametrize("document", DOCS)
def test_links_lead_somewhere(document: str) -> None:
    path = ROOT / document
    links = re.findall(r"\]\((?!https?:)([^)]+)\)", path.read_text())

    for link in links:
        file, _, anchor = link.partition("#")
        target = path.parent / file if file else path
        assert target.exists(), link
        if anchor:
            headings = re.findall(r"^#+ (.+)$", target.read_text(), re.MULTILINE)
            assert anchor in [heading.lower().replace(" ", "-") for heading in headings], link


@pytest.mark.parametrize("document", DOCS)
def test_documented_commands_exist(document: str) -> None:
    """Every baw command is accepted with its options, and every script and test folder exists."""
    known = typer.main.get_command(app).commands

    for words in commands((ROOT / document).read_text()):
        for word in words:
            if word.startswith(("scripts/", "tests/")):
                assert (ROOT / word).exists(), word
        if "baw" in words:
            name, *arguments = words[words.index("baw") + 1 :]
            assert name in known
            known[name].make_context(name, arguments)


def test_every_published_table_is_listed_with_its_key(tmp_path: Path) -> None:
    """The keys are the ones that the uniqueness tests check."""
    assert run_dbt(tmp_path, "parse", "--target", "ci").returncode == 0
    nodes = json.loads((tmp_path / "target/manifest.json").read_text())["nodes"].values()
    keys: dict[str, set[str]] = {
        node["name"]: set()
        for node in nodes
        if node["resource_type"] == "model" and node["schema"] == "baw_analytics"
    }
    for node in nodes:
        test = node.get("test_metadata") or {}
        model = (node.get("attached_node") or "").split(".")[-1]
        if model in keys and test.get("name") == "unique":
            keys[model] = {test["kwargs"]["column_name"]}
        if model in keys and test.get("name") == "unique_grain":
            keys[model] = set(test["kwargs"]["columns"])

    listed = {
        name.strip("`"): set(re.findall(r"`(\w+)`", key))
        for name, _, key in table("models/README.md", "Published tables")
    }

    assert listed == keys


def test_every_metric_is_listed_with_its_minimum_sample() -> None:
    listed = {
        name.strip("`"): (formula.lower(), int(sample))
        for name, formula, sample in table("models/README.md", "Metrics")
    }

    assert listed == {
        metric.name: (metric.formula.lower(), metric.minimum_sample)
        for metric in load_catalog().metrics
    }


def test_readme_gives_the_recorded_totals() -> None:
    totals = [
        dict(re.findall(r"^\| (.+?) \| (.+?) \|$", (ROOT / document).read_text(), re.MULTILINE))
        for document in ("README.md", "docs/rebuild.md")
    ]

    assert totals[0]["Plate appearances"] == totals[1]["Plate appearances"]
    pitches = [re.match(r"[\d,]+ in [\d,]+ games", total["Pitches"]) for total in totals]
    assert pitches[0] and pitches[1] and pitches[0][0] == pitches[1][0]


@pytest.mark.parametrize("document", [*DOCS, "models/overview.md"])
def test_no_project_bucket_or_address_is_named(document: str) -> None:
    """The repository is public. The bucket of a project is called baw-<project ID>."""
    names = (r"gs://", r"\bbaw-\w", r"[\w-]+[.:]baw_", r"GCP_PROJECT_\w+=", r"--project", r"\w@\w")

    assert re.findall("|".join(names), (ROOT / document).read_text()) == []
