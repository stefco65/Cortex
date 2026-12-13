"""Wyodrębnianie wiedzy w locie (ADR 0009): prefiltr, ekstrakcja, decyzje, kolejka, wejścia."""

from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from starlette.testclient import TestClient
from typer.testing import CliRunner

from cortex import capture
from cortex.capture import (
    CAPTURE_ACTOR,
    CaptureProcessor,
    CaptureSettings,
    LiveRulesExtractor,
    ingest,
    prefilter,
    prepare,
)
from cortex.chats import ClaudeExtractor, OllamaExtractor
from cortex.cli import app
from cortex.config import Config
from cortex.demo import load_demo
from cortex.hooks import Client, capture_prompt
from cortex.installer import SetupOptions, setup_client
from cortex.models import (
    FactKind,
    IntegrationMode,
    ProposalKind,
    Provenance,
    Sensitivity,
    Status,
)
from cortex.security import IntegrationService
from cortex.service import MemoryService
from cortex.store.sqlite import SqliteStore

runner = CliRunner()
CONFIG = Config(db_path=Path(":memory:"))

FACT: dict[str, Any] = {
    "content": "",
    "kind": "attribute",
    "subject": "user",
    "subject_type": "person",
    "category": "other",
    "attribute": "",
    "value": "",
    "single_value": True,
    "durability": "permanent",
    "confidence": 0.95,
    "sensitive": False,
    "secret": False,
    "evidence": "",
}


class FakeClient:
    """Udaje klienta Anthropic; zapamiętuje wywołania (``messages`` i ``beta.messages``)."""

    def __init__(self, facts: list[dict[str, Any]]) -> None:
        self.facts = [{**FACT, **f} for f in facts]
        self.calls: list[dict[str, Any]] = []
        self.beta_calls: list[dict[str, Any]] = []
        self.messages = SimpleNamespace(parse=self.parse)
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self.beta_parse))

    def parse(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        parsed = kwargs["output_format"].model_validate({"facts": self.facts})
        return SimpleNamespace(stop_reason="end_turn", parsed_output=parsed)

    def beta_parse(self, **kwargs: Any) -> Any:
        self.beta_calls.append(kwargs)
        return self.parse(**kwargs)


@pytest.fixture
def owner(svc: MemoryService) -> MemoryService:
    load_demo(svc)  # profil „Ja” (person, global) i projekty
    return svc


def run(svc: MemoryService, text: str, extractor: Any = None, **settings: Any) -> Any:
    """Przechwytuje tekst i od razu przetwarza kolejkę; zwraca raport tego wpisu."""
    result = ingest(svc.store, text, client="test")
    if result.status != "pending":
        return result
    processor = CaptureProcessor(
        svc.store,
        CONFIG,
        CaptureSettings(enabled=True, extractor="rules", **settings),
        extractor or LiveRulesExtractor(),
    )
    reports = processor.run()
    assert [r.id for r in reports] == [result.id]
    return reports[0]


# ---------------------------------------------------------------------- prefiltr


def test_prefilter_lets_through_only_statements() -> None:
    assert prefilter("mam wzrost 195").passed
    assert prefilter("Wolę krótkie odpowiedzi.").passed
    assert prefilter("Zapamiętaj: serwer stoi w Hetznerze").passed
    assert prefilter("I live in Berlin and work at Acme.").passed
    for command in (
        "napraw ten błąd w pliku main.py",
        "Dodaj testy do modułu płatności i uruchom ruff.",
        "Fix the failing CI job",
        "ok",
    ):
        assert not prefilter(command).passed, command
    assert prefilter("x " * 3000).reason == "długi wklejony tekst"
    verdict = prefilter("Dodaj testy do modułu płatności.", semantic_available=True)
    assert not verdict.passed and verdict.semantic


def test_prepare_redacts_secrets_and_drops_injected() -> None:
    text, count = prepare("Mój token do Hetznera: token=abcd1234efgh i klucz sk-" + "a" * 24)
    assert count == 2 and "abcd1234" not in text and "sk-aaa" not in text
    assert "[SEKRET]" in text and prefilter(text).passed
    assert prepare("<system-reminder>mam wzrost 195</system-reminder>")[0] == ""


# ---------------------------------------------------------------------- reguły i decyzje


def test_height_goes_to_profile_and_change_is_proposed(owner: MemoryService) -> None:
    report = run(owner, "Hej, mam wzrost 195, jaki rower mi pasuje?")
    [saved] = report.outcomes
    assert saved.status == "saved" and saved.key == "body.height"
    fact = owner.store.get_fact(saved.id)
    assert fact is not None and fact.content == "Ja ma 195 cm wzrostu."
    assert fact.subject_id == owner.resolve_entity("Ja").id
    assert fact.key == "body.height" and fact.provenance == Provenance.USER_STATED
    assert fact.created_by == CAPTURE_ACTOR and fact.source_id is not None
    source = owner.store.get_source(fact.source_id)
    assert source is not None and source.excerpt and "wzrost 195" in source.excerpt

    again = run(owner, "Mam 195 cm wzrostu.")
    assert again.outcomes[0].status == "duplicate" and again.outcomes[0].id == fact.id

    change = run(owner, "mój wzrost to 190 cm")
    [outcome] = change.outcomes
    assert outcome.status == "change"
    proposal = owner.store.get_proposal(outcome.id)
    assert proposal is not None and proposal.kind == ProposalKind.SUPERSEDE_FACT
    assert proposal.target_id == fact.id and "body.height" in (proposal.reason or "")

    from cortex.governance import GovernanceService

    new_id = GovernanceService(owner).accept(proposal.id)
    new = owner.store.get_fact(new_id)
    old = owner.store.get_fact(fact.id)
    assert new is not None and new.key == "body.height" and "190" in new.content
    assert old is not None and old.status == Status.SUPERSEDED

    # Zapis tekstu: po przetworzeniu zostaje tylko wynik.
    rows = owner.store.list_captures()
    assert all(r["text"] is None for r in rows)
    assert rows[0]["result"]["counts"] == {"change": 1}


def test_rules_preferences_wait_for_review(owner: MemoryService) -> None:
    city = run(owner, "Mieszkam w Gdańsku, pomóż mi z tym skryptem")
    assert (
        city.outcomes[0].content == "Ja mieszka w Gdańsku." and city.outcomes[0].status == "saved"
    )
    report = run(owner, "Wolę krótkie odpowiedzi po polsku.")
    [outcome] = report.outcomes
    assert outcome.status == "proposed"  # reguły offline: pewność 0.7, do przeglądu
    assert owner.store.get_proposal(outcome.id) is not None


def test_commands_are_skipped_without_storing_text(owner: MemoryService) -> None:
    result = run(owner, "napraw ten błąd w pliku main.py")
    assert result.status == "skipped"
    [row] = owner.store.list_captures()
    assert row["status"] == "skipped" and row["text"] is None


# ---------------------------------------------------------------------- model


def test_model_extraction_with_haiku(owner: MemoryService) -> None:
    client = FakeClient(
        [
            {
                "content": "Ja ma 195 cm wzrostu.",
                "category": "body",
                "attribute": "height",
                "value": "195 cm",
                "evidence": "mam wzrost 195",
            },
            {
                "content": "Ja jest uczulony na orzechy.",
                "category": "health",
                "attribute": "allergies",
                "single_value": False,
                "value": "orzechy",
                "sensitive": True,
                "evidence": "jestem uczulony na orzechy",
            },
            {
                "content": "Asystenci mają zawsze odpowiadać po polsku.",
                "kind": "rule",
                "category": "preferences",
                "attribute": "language",
                "evidence": "zawsze po polsku",
            },
            {
                "content": "Ja jest dziś zmęczony.",
                "kind": "state",
                "durability": "temporary",
                "evidence": "jestem dziś zmęczony",
            },
            {
                "content": "Ja pewnie lubi rowery.",
                "kind": "preference",
                "single_value": False,
                "confidence": 0.9,
                "evidence": "coś czego nie powiedział",
            },
        ]
    )
    text = (
        "mam wzrost 195 i jestem uczulony na orzechy. Odpowiadaj zawsze po polsku. "
        "Jestem dziś zmęczony."
    )
    report = run(owner, text, ClaudeExtractor("claude-haiku-5-5", client=client))
    status = {o.content: o.status for o in report.outcomes}
    assert status["Ja ma 195 cm wzrostu."] == "saved"
    assert status["Ja jest uczulony na orzechy."] == "saved"
    assert status["Asystenci mają zawsze odpowiadać po polsku."] == "proposed"  # zasada
    assert status["Ja jest dziś zmęczony."] == "dropped"  # chwilowe
    assert status["Ja pewnie lubi rowery."] == "proposed"  # cytatu nie ma w tekście

    allergy = next(o for o in report.outcomes if "orzechy" in o.content)
    fact = owner.store.get_fact(str(allergy.id))
    assert fact is not None and fact.sensitivity == Sensitivity.SENSITIVE and fact.key is None
    guess = next(o for o in report.outcomes if "rowery" in o.content)
    proposal = owner.store.get_proposal(str(guess.id))
    assert proposal is not None and proposal.payload["provenance"] == Provenance.MODEL_INFERRED

    [call] = client.calls  # Haiku: zwykłe messages.parse, bez beta fallbacks
    assert call["model"] == "claude-haiku-5-5" and "fallbacks" not in call
    assert client.beta_calls == []
    assert "Użytkownik: mam wzrost 195" in call["messages"][0]["content"]


def test_known_keys_are_passed_to_model(owner: MemoryService) -> None:
    run(owner, "mam wzrost 195")
    client = FakeClient([])
    report = run(
        owner, "mój wzrost się zmienił", ClaudeExtractor("claude-haiku-5-5", client=client)
    )
    assert report.reason == "model nie znalazł trwałych faktów"
    assert "body.height" in client.calls[0]["messages"][0]["content"]


def test_secrets_become_references_only(owner: MemoryService) -> None:
    client = FakeClient(
        [
            {
                "content": "Ja ma token API do Hetznera.",
                "category": "tools",
                "attribute": "hetzner_token",
                "secret": True,
                "evidence": "Mój token do API Hetznera",
            }
        ]
    )
    report = run(
        owner,
        "Mój token do API Hetznera: token=abcdef123456",
        ClaudeExtractor("claude-haiku-5-5", client=client),
    )
    sent = client.calls[0]["messages"][0]["content"]
    assert "abcdef123456" not in sent and "[SEKRET]" in sent
    [outcome] = report.outcomes
    assert outcome.status == "proposed" and "secret_ref" in outcome.content
    proposal = owner.store.get_proposal(str(outcome.id))
    assert proposal is not None and proposal.payload["meta"]["secret"] is True
    assert "abcdef" not in json.dumps(proposal.payload)


def test_auto_off_sends_everything_to_review(owner: MemoryService) -> None:
    report = run(owner, "mam wzrost 195", auto=False)
    assert report.outcomes[0].status == "proposed"


def test_new_project_entity_is_proposed(owner: MemoryService) -> None:
    client = FakeClient(
        [
            {
                "content": "Projekt Kosmos używa Rust.",
                "subject": "Kosmos",
                "subject_type": "project",
                "category": "project",
                "attribute": "language",
                "value": "Rust",
                "evidence": "nasz projekt Kosmos jest w Rust",
            }
        ]
    )
    report = run(
        owner, "nasz projekt Kosmos jest w Rust", ClaudeExtractor("claude-haiku-5-5", client=client)
    )
    [outcome] = report.outcomes
    assert outcome.status == "proposed"
    proposal = owner.store.get_proposal(str(outcome.id))
    assert proposal is not None and proposal.payload["new_subject"]["name"] == "Kosmos"


def test_ollama_backend(owner: MemoryService) -> None:
    sent: list[dict[str, Any]] = []

    def opener(request: Any, timeout: float) -> Any:
        sent.append(json.loads(request.data))
        body = {
            "facts": [
                {
                    **FACT,
                    "content": "Ja mieszka w Krakowie.",
                    "category": "location",
                    "attribute": "city",
                    "value": "Kraków",
                    "evidence": "mieszkam w Krakowie",
                }
            ]
        }
        return io.BytesIO(json.dumps({"message": {"content": json.dumps(body)}}).encode())

    extractor = OllamaExtractor("qwen2.5:3b", "http://localhost:11434", opener=opener)
    report = run(owner, "mieszkam w Krakowie", extractor)
    assert report.outcomes[0].status == "saved" and report.outcomes[0].key == "location.city"
    assert sent[0]["model"] == "qwen2.5:3b" and sent[0]["format"]["type"] == "object"


def test_errors_are_retried_then_dropped(owner: MemoryService) -> None:
    class Broken:
        name = "broken"

        def extract(self, conv: Any, ctx: Any) -> list[Any]:
            raise RuntimeError("model niedostępny")

    result = ingest(owner.store, "mam wzrost 195", client="test")
    settings = CaptureSettings(enabled=True)
    processor = CaptureProcessor(owner.store, CONFIG, settings, Broken())
    processor.run()
    [row] = owner.store.list_captures()
    assert row["status"] == "pending" and row["text"] and row["attempts"] == 1
    processor.run()
    processor.run()
    [row] = owner.store.list_captures()
    assert row["id"] == result.id and row["status"] == "error" and row["text"] is None


def test_missing_profile_is_reported(svc: MemoryService) -> None:
    ingest(svc.store, "mam wzrost 195", client="test")
    CaptureProcessor(svc.store, CONFIG, CaptureSettings(enabled=True, extractor="rules")).run()
    [row] = svc.store.list_captures()
    assert row["status"] == "error" and "profilu" in row["reason"]


# ---------------------------------------------------------------------- wejścia


def test_hook_enqueues_only_when_enabled(
    owner: MemoryService, monkeypatch: pytest.MonkeyPatch
) -> None:
    spawned: list[str | None] = []
    monkeypatch.setattr(capture, "spawn_worker", lambda db: spawned.append(db) or True)
    data = {"prompt": "mam wzrost 195", "session_id": "s1", "cwd": "/tmp"}
    assert capture_prompt(owner.store, CONFIG, Client.CLAUDE, data, "/x.db") is None
    CaptureSettings(enabled=True, extractor="rules").save(owner.store)
    assert capture_prompt(owner.store, CONFIG, Client.CLAUDE, data, "/x.db") == "pending"
    assert spawned == ["/x.db"]
    command = {"prompt": "uruchom testy", "session_id": "s1"}
    assert capture_prompt(owner.store, CONFIG, Client.CODEX, command, None) == "skipped"
    assert spawned == ["/x.db"]
    rows = owner.store.list_captures()
    assert {r["client"] for r in rows} == {"claude", "codex"}


def test_cli_capture_and_ingest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORTEX_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("CORTEX_DB", str(tmp_path / "c.db"))
    assert runner.invoke(app, ["demo"]).exit_code == 0
    result = runner.invoke(app, ["capture", "on", "-x", "rules"])
    assert result.exit_code == 0, result.output
    result = runner.invoke(app, ["ingest", "mam wzrost 195", "--wait"])
    assert result.exit_code == 0, result.output
    assert "[zapisano] Ja ma 195 cm wzrostu.  (body.height)" in result.output
    result = runner.invoke(app, ["ingest", "napraw build"])
    assert "Odfiltrowano" in result.output
    status = json.loads(runner.invoke(app, ["--json", "capture", "status"]).output)
    assert status["settings"]["enabled"] is True
    assert status["today"]["saved"] == 1 and status["today"]["skipped"] == 1
    log = runner.invoke(app, ["capture", "log"]).output
    assert "body.height" in log and "mam wzrost" not in log
    assert runner.invoke(app, ["capture", "off"]).exit_code == 0
    assert runner.invoke(app, ["capture", "on", "-x", "nieznany"]).exit_code != 0


def test_setup_keeps_prompt_hook_for_capture(tmp_path: Path) -> None:
    opts = SetupOptions(executable="cortex", prompt_context=False)
    setup_client(Client.CLAUDE, opts, tmp_path)
    data = json.loads((tmp_path / ".claude" / "settings.json").read_text())
    command = data["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"]
    assert command.endswith("hook prompt --client claude --no-context")
    opts = SetupOptions(executable="cortex", prompt_context=False, capture=False)
    setup_client(Client.CLAUDE, opts, tmp_path / "b")
    data = json.loads((tmp_path / "b" / ".claude" / "settings.json").read_text())
    assert "UserPromptSubmit" not in data["hooks"]


def test_http_ingest_endpoint(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from cortex.mcp_server import build_server, sqlite_factory

    db = tmp_path / "c.db"
    store = SqliteStore(db)
    load_demo(MemoryService(store, Config(db_path=db)))
    integrations = IntegrationService(store)
    _, writer = integrations.add("telefon", IntegrationMode.PROPOSE)
    _, reader = integrations.add("czytnik", IntegrationMode.READ)
    store.close()
    started: list[Any] = []
    monkeypatch.setattr(capture, "run_in_thread", lambda factory: started.append(factory))

    server = build_server(sqlite_factory(str(db)), config=Config(db_path=db), token_auth=True)
    client = TestClient(server.streamable_http_app())
    ok = client.post(
        "/ingest",
        json={"text": "mam wzrost 195"},
        headers={"Authorization": f"Bearer {writer}"},
    )
    assert ok.status_code == 202 and ok.json()["status"] == "pending"
    assert len(started) == 1
    assert client.post("/ingest", json={"text": "x"}).status_code == 401
    denied = client.post(
        "/ingest", json={"text": "mam 30 lat"}, headers={"Authorization": f"Bearer {reader}"}
    )
    assert denied.status_code == 403
    bad = client.post("/ingest", json={}, headers={"Authorization": f"Bearer {writer}"})
    assert bad.status_code == 400

    store = SqliteStore(db)
    [row] = store.list_captures()
    assert row["client"] == "telefon" and row["status"] == "pending"
    CaptureProcessor(store, Config(db_path=db), CaptureSettings(extractor="rules")).run()
    facts = store.facts_created("2000-01-01", CAPTURE_ACTOR)
    assert [f.key for f in facts] == ["body.height"]
    store.close()


def test_today_view(tmp_path: Path) -> None:
    from cortex.web import create_app

    db = tmp_path / "c.db"
    store = SqliteStore(db)
    svc = MemoryService(store, Config(db_path=db))
    load_demo(svc)
    run(svc, "mam wzrost 195")
    run(svc, "Wolę krótkie odpowiedzi po polsku.")
    store.close()
    key = "test-owner-key-0123456789"
    web = TestClient(create_app(Config(db_path=db), key), base_url="http://127.0.0.1:8770")
    web.post("/login", data={"key": key, "next": "/today"})
    page = web.get("/today").text
    assert "Co zapamiętałem dziś" in page
    assert "Ja ma 195 cm wzrostu." in page and "body.height" in page
    assert "Wolę krótkie odpowiedzi po polsku." in page  # czeka na decyzję
    assert "Cofnij" in page


def test_default_auto_kinds() -> None:
    kinds = CaptureSettings().auto_kinds
    assert FactKind.ATTRIBUTE.value in kinds and FactKind.PREFERENCE.value in kinds
    assert FactKind.RULE.value not in kinds and FactKind.DECISION.value not in kinds


def test_semantic_stage(owner: MemoryService, monkeypatch: pytest.MonkeyPatch) -> None:
    from cortex.capture import PROTOTYPES, semantic_check

    class Embedder:
        def __init__(self, close: bool) -> None:
            self.close = close

        def embed(self, texts: list[str]) -> list[list[float]]:
            protos = [[1.0, 0.0] for _ in PROTOTYPES]
            rest = [[1.0, 0.1] if self.close else [0.0, 1.0] for _ in texts[len(PROTOTYPES) :]]
            return protos + rest

    near = SimpleNamespace(embedder=Embedder(True))
    far = SimpleNamespace(embedder=Embedder(False))
    assert semantic_check(near, "Rower kupiłem w zeszłym roku na wyjazdy.")
    assert not semantic_check(far, "Uruchom testy jednostkowe w katalogu src.")

    # Wpis oznaczony do sprawdzenia wektorami, gdy indeksu brak: odrzucony bez modelu.
    owner.store.add_capture(
        {
            "id": "cap_x",
            "received_at": "2026-01-01T00:00:00+00:00",
            "client": "test",
            "text": "Rower kupiłem w zeszłym roku.",
            "status": "pending",
            "reason": "semantic",
        }
    )
    processor = CaptureProcessor(owner.store, CONFIG, CaptureSettings(extractor="rules"))
    [report] = processor.run()
    assert report.status == "skipped" and report.reason == "brak deklaracji (wektory)"


def test_key_survives_export_and_import(owner: MemoryService) -> None:
    from cortex.jsonl import export_jsonl, import_jsonl

    run(owner, "mam wzrost 195")
    buffer = io.StringIO()
    export_jsonl(owner.store, buffer)
    assert '"key": "body.height"' in buffer.getvalue()
    target = SqliteStore(":memory:")
    try:
        buffer.seek(0)
        import_jsonl(target, buffer)
        profile = owner.resolve_entity("Ja").id
        assert [f.content for f in target.facts_by_key(profile, "body.height")] == [
            "Ja ma 195 cm wzrostu."
        ]
    finally:
        target.close()
