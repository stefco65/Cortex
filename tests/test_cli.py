from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from cortex import __version__
from cortex.cli import app
from cortex.models import FactKind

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


def test_review_queue_and_conflicts(db: Path) -> None:
    from cortex.config import Config
    from cortex.governance import GovernanceService
    from cortex.service import MemoryService
    from cortex.store.sqlite import SqliteStore

    run("demo")
    store = SqliteStore(db)
    agent = GovernanceService(MemoryService(store, Config(db_path=db), actor="agent:codex"))
    first = agent.propose_fact("Zadaniownik", "Zadaniownik używa FastAPI.", kind=FactKind.ATTRIBUTE)
    agent.propose_fact("Zadaniownik", "Zadaniownik ma testy w pytest.")
    agent.propose_fact("Ja", "Lubi pracować nocą.", kind=FactKind.PREFERENCE)
    store.close()

    listing = run("proposal", "list")
    assert "Zadaniownik używa FastAPI." in listing and "agent:codex" in listing

    out = run("review", input="a\no\nduplikat\nq\n")
    assert "Rozpatrzono 2 z 3" in out
    assert "FastAPI" in run("search", "fastapi")
    assert "Brak wyników" in run("search", "pytest")
    assert "Lubi pracować nocą" in run("proposal", "list")
    shown = json.loads(run("--json", "proposal", "show", str(first.proposal_id)))
    assert shown["status"] == "accepted"

    fact_id = json.loads(run("--json", "search", "fastapi"))[0]["object_id"]
    reported = json.loads(run("--json", "conflict", "report", fact_id, "-r", "Django?"))
    assert "Django?" in run("conflict", "list")
    run("conflict", "resolve", reported["id"], "--dismiss")
    assert "Brak konfliktów" in run("conflict", "list")


def test_integrations_audit_backup(db: Path, tmp_path: Path) -> None:
    run("demo")
    created = json.loads(
        run("--json", "integration", "add", "codex", "-m", "write", "-s", "global")
    )
    assert created["token"].startswith("ctx_")
    listing = run("integration", "list")
    assert "codex" in listing and created["token"] not in listing
    run("integration", "edit", "codex", "-m", "read")
    assert "read" in run("integration", "list")
    run("integration", "revoke", "codex")
    assert "unieważniona" in run("integration", "list")
    assert "Dziennik jest pusty" in run("audit")

    copy = tmp_path / "kopia" / "c.db"
    run("backup", str(copy))
    assert "PostgreSQL" in run("--db", str(copy), "search", "postgres")
    failed = runner.invoke(app, ["backup", str(copy)])
    assert failed.exit_code == 1

    http = runner.invoke(app, ["mcp", "-t", "http"])
    assert http.exit_code == 1 and "tokenów" in http.output
