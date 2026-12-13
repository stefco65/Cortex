from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from cortex.cli import app
from cortex.config import Config
from cortex.demo import load_demo
from cortex.hooks import Client, detect_project, should_nudge, stop_output
from cortex.installer import (
    MARK_START,
    SetupOptions,
    merge_hooks,
    merge_instructions,
    setup_client,
)
from cortex.reader import MemoryReader
from cortex.service import MemoryService
from cortex.store.sqlite import SqliteStore

runner = CliRunner()


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("CORTEX_HOME", str(tmp_path / "home"))
    db = tmp_path / "hooks.db"
    monkeypatch.setenv("CORTEX_DB", str(db))
    store = SqliteStore(db)
    svc = MemoryService(store, Config(db_path=db))
    load_demo(svc)
    work = tmp_path / "kod" / "sklep"
    (work / "src").mkdir(parents=True)
    svc.update_entity("Sklep Demo", attributes={"path": str(work)})
    repo = tmp_path / "kod" / "zadania"
    (repo / ".git").mkdir(parents=True)
    (repo / ".git" / "config").write_text(
        '[remote "origin"]\n\turl = git@github.com:kacper/Zadaniownik.git\n'
    )
    svc.update_entity(
        "Zadaniownik", attributes={"repository": "https://github.com/kacper/zadaniownik"}
    )
    store.close()
    return tmp_path


def test_detect_project(env: Path) -> None:
    store = SqliteStore(env / "hooks.db")
    reader = MemoryReader(store)
    try:
        assert detect_project(reader, str(env / "kod" / "sklep" / "src")).name == "Sklep Demo"  # type: ignore[union-attr]
        assert detect_project(reader, str(env / "kod" / "zadania")).name == "Zadaniownik"  # type: ignore[union-attr]
        other = env / "kod" / "zadaniownik"
        other.mkdir()
        assert detect_project(reader, str(other)).name == "Zadaniownik"  # type: ignore[union-attr]
        assert detect_project(reader, str(env)) is None
    finally:
        store.close()


def _hook(event: str, client: str, payload: dict[str, object]) -> str:
    result = runner.invoke(app, ["hook", event, "--client", client], input=json.dumps(payload))
    assert result.exit_code == 0, result.output
    return result.output


def test_session_start_and_prompt_hooks(env: Path) -> None:
    out = json.loads(
        _hook("session-start", "claude", {"cwd": str(env / "kod" / "sklep"), "session_id": "s1"})
    )
    context = out["hookSpecificOutput"]["additionalContext"]
    assert out["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    assert "projekt Sklep Demo" in context and "JSONB" in context

    gemini = json.loads(_hook("prompt", "gemini", {"prompt": "Jaką bazę danych ma sklep?"}))
    assert gemini["hookSpecificOutput"]["hookEventName"] == "BeforeAgent"
    assert "PostgreSQL" in gemini["hookSpecificOutput"]["additionalContext"]

    assert _hook("prompt", "codex", {"prompt": "Napisz wiersz o jesieni w górach."}) == ""
    assert _hook("prompt", "codex", {"prompt": "ok"}) == ""

    store = SqliteStore(env / "hooks.db")
    try:
        operations = [e.operation for e in store.list_audit()]
        assert "hook:session-start" in operations and "hook:prompt" in operations
    finally:
        store.close()


def test_hook_never_fails(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORTEX_DB", str(env))  # katalog zamiast pliku bazy
    assert _hook("session-start", "claude", {"cwd": "/"}) == ""
    result = runner.invoke(app, ["hook", "prompt"], input="to nie json")
    assert result.exit_code == 0
    assert (env / "home" / "hooks.log").exists()


def test_stop_nudges_once_after_work(env: Path) -> None:
    payload = {"session_id": "abc", "stop_hook_active": False}
    assert not should_nudge(payload)  # brak pracy w sesji
    for _ in range(3):
        _hook("prompt", "claude", {"session_id": "abc", "prompt": "krótko"})
    assert json.loads(_hook("stop", "claude", payload))["decision"] == "block"
    assert _hook("stop", "claude", payload) == ""  # tylko raz
    assert not should_nudge({"session_id": "x", "stop_hook_active": True})
    assert stop_output(Client.GEMINI)["decision"] == "deny"


def test_setup_merges_and_removes(tmp_path: Path) -> None:
    home = tmp_path
    settings = home / ".claude" / "settings.json"
    settings.parent.mkdir()
    foreign = {"type": "command", "command": "~/bin/lint.sh"}
    settings.write_text(json.dumps({"model": "opus", "hooks": {"Stop": [{"hooks": [foreign]}]}}))
    (home / ".claude" / "CLAUDE.md").write_text("# Moje zasady\n- krótko\n")
    opts = SetupOptions(executable="/usr/local/bin/cortex", integration="laptop")

    report = setup_client(Client.CLAUDE, opts, home)
    assert len(report.changed) == 2 and "claude mcp add" in report.commands[0]
    data = json.loads(settings.read_text())
    assert data["model"] == "opus"
    assert foreign in [h for g in data["hooks"]["Stop"] for h in g["hooks"]]
    start = data["hooks"]["SessionStart"][0]
    assert start["matcher"].startswith("startup")
    assert "hook session-start --client claude --integration laptop" in start["hooks"][0]["command"]
    assert MARK_START in (home / ".claude" / "CLAUDE.md").read_text()
    assert (home / ".claude" / "settings.json.bak-cortex").exists()

    assert setup_client(Client.CLAUDE, opts, home).changed == []  # idempotentne

    setup_client(Client.CLAUDE, opts, home, remove=True)
    data = json.loads(settings.read_text())
    assert data["hooks"] == {"Stop": [{"hooks": [foreign]}]}
    assert (home / ".claude" / "CLAUDE.md").read_text() == "# Moje zasady\n- krótko\n"


def test_setup_codex_and_gemini_shapes(tmp_path: Path) -> None:
    opts = SetupOptions(executable="cortex", nudge=False)
    setup_client(Client.CODEX, opts, tmp_path, instructions=False)
    codex = json.loads((tmp_path / ".codex" / "hooks.json").read_text())
    assert set(codex["hooks"]) == {"SessionStart", "UserPromptSubmit"}

    gemini = merge_hooks({"theme": "x"}, Client.GEMINI, SetupOptions(executable="cortex"))
    assert set(gemini["hooks"]) == {"SessionStart", "BeforeAgent", "AfterAgent"}
    handler = gemini["hooks"]["AfterAgent"][0]["hooks"][0]
    assert handler["timeout"] == 15000 and handler["name"] == "cortex-stop"
    assert merge_instructions("", add=False) == ""


def test_import_notes(env: Path) -> None:
    notes = env / "pamiec.md"
    notes.write_text(
        "# Pamięć\n\n- Preferuje uv zamiast pip.\n- [x] Używa Fedory na laptopie.\n"
        "```\nkod nie jest faktem\n```\n- Preferuje uv zamiast pip.\n"
        "- api_key = sk-abcdefghijklmnopqrstuvwx\n"
    )
    result = runner.invoke(app, ["--json", "import-notes", str(notes), "-e", "Ja"])
    assert result.exit_code == 0, result.output
    summary = json.loads(result.output)
    assert summary["lines"] == 3
    assert summary["results"] == {"proposed": 2}
    assert len(summary["skipped"]) == 1
    listing = runner.invoke(app, ["proposal", "list"]).output
    assert "Używa Fedory na laptopie." in listing and "agent:import" in listing
