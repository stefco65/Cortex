from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from cortex import __version__
from cortex.cli import app

runner = CliRunner()


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("CORTEX_HOME", str(tmp_path))
    path = tmp_path / "cli.db"
    monkeypatch.setenv("CORTEX_DB", str(path))
    return path


def run(*args: str, input: str | None = None) -> str:
    result = runner.invoke(app, list(args), input=input)
    assert result.exit_code == 0, result.output
    return result.output


def test_version() -> None:
    assert __version__ in run("version")


def test_full_flow(db: Path, tmp_path: Path) -> None:
    run("init")
    assert db.exists()
    entity = json.loads(run("--json", "entity", "add", "project", "Cortex", "-a", "ctx"))
    run("entity", "add", "technology", "SQLite")
    run("relate", "Cortex", "uses", "SQLite")
    src = json.loads(run("--json", "source", "add", "conversation", "--title", "czat"))
    fact = json.loads(
        run(
            "--json",
            "fact",
            "add",
            "ctx",
            "Cortex trzyma dane w SQLite.",
            "-k",
            "decision",
            "--about",
            "SQLite",
            "--source",
            src["id"],
        )
    )
    assert fact["about_ids"] and fact["source_id"] == src["id"]

    hits = json.loads(run("--json", "search", "sqlite", "-o", "fact"))
    assert [h["object_id"] for h in hits] == [fact["id"]]
    shown = json.loads(run("--json", "entity", "show", entity["id"]))
    assert len(shown["facts"]) == 1 and len(shown["relations"]) == 1
    assert "SQLite" in run("related", "Cortex")

    new = json.loads(
        run("--json", "fact", "supersede", fact["id"], "Cortex trzyma dane w SQLite (WAL).")
    )
    assert "supersede" in run("history", fact["id"])
    run("entity", "edit", "Cortex", "--attr", "repo=stefco65/Cortex", "-r", "repo")
    assert "repo" in run("entity", "show", "Cortex")

    run("delete", new["id"], input="y\n")
    assert "Brak wyników" in run("search", "WAL")

    out = tmp_path / "dump.jsonl"
    run("export", str(out))
    run("--db", str(tmp_path / "copy.db"), "import", str(out))
    assert "Cortex" in run("--db", str(tmp_path / "copy.db"), "entity", "list")


def test_errors_are_friendly(db: Path) -> None:
    result = runner.invoke(app, ["entity", "add", "nope", "X"])
    assert result.exit_code == 1
    assert "Nieznany typ encji" in result.output
    result = runner.invoke(app, ["entity", "show", "brak"])
    assert result.exit_code == 1 and "Nie znaleziono" in result.output


def test_demo(db: Path) -> None:
    run("demo")
    assert "PostgreSQL" in run("search", "postgres")
    result = runner.invoke(app, ["demo"])
    assert result.exit_code == 1


def test_context_preview(db: Path) -> None:
    run("demo")
    out = run("context", "baza sklepu", "--budget", "400")
    assert "JSONB" in out and "/400 tokenów" in out
    data = json.loads(run("--json", "context", "-s", "project:zadaniownik"))
    assert data["scopes"] == ["project:zadaniownik"]
    assert "Sklep Demo" not in data["text"]
