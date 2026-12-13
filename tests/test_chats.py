"""Import historii rozmów: czytniki formatów, ekstrakcja i propozycje."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from typer.testing import CliRunner

from cortex.chats import (
    ChatFormat,
    ChatImporter,
    ClaudeExtractor,
    Conversation,
    ExtractionContext,
    RulesExtractor,
    Turn,
    detect_format,
    local_sources,
    read_paths,
)
from cortex.cli import app
from cortex.demo import load_demo
from cortex.governance import GovernanceService
from cortex.models import FactKind, ProposalStatus, Provenance
from cortex.service import CortexError, MemoryService


def write(path: Path, data: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    return path


def chatgpt_export(path: Path) -> Path:
    def node(nid: str, parent: str | None, role: str, text: str, hidden: bool = False) -> Any:
        return {
            "id": nid,
            "parent": parent,
            "message": {
                "author": {"role": role},
                "create_time": 1765000000,
                "content": {"content_type": "text", "parts": [text]},
                "metadata": {"is_visually_hidden_from_conversation": hidden},
            },
        }

    mapping = {
        "root": {"id": "root", "parent": None, "message": None},
        "s": node("s", "root", "system", "You are ChatGPT", hidden=True),
        "u1": node("u1", "s", "user", "Wolę odpowiedzi po polsku. Jak skonfigurować nginx?"),
        "a1": node("a1", "u1", "assistant", "Oto konfiguracja nginx..."),
        "u2": node("u2", "a1", "user", "Zawsze używaj tabulatorów w Makefile."),
        "old": node("old", "a1", "user", "Porzucona gałąź rozmowy: wolę spacje."),
    }
    return write(
        path,
        [
            {
                "title": "Nginx",
                "create_time": 1765000000,
                "conversation_id": "c1",
                "mapping": mapping,
                "current_node": "u2",
            }
        ],
    )


def claude_export(path: Path) -> Path:
    return write(
        path,
        [
            {
                "uuid": "conv-1",
                "name": "Backend",
                "created_at": "2026-11-01T10:00:00Z",
                "chat_messages": [
                    {
                        "sender": "human",
                        "text": "Zdecydowaliśmy, że API będzie w FastAPI.",
                        "created_at": "2026-11-01T10:00:00Z",
                    },
                    {"sender": "assistant", "text": "Dobrze.", "content": []},
                    {
                        "sender": "human",
                        "text": "",
                        "content": [
                            {"type": "text", "text": "I prefer short answers without emojis."}
                        ],
                    },
                ],
            }
        ],
    )


def claude_code_session(path: Path, cwd: str) -> Path:
    return write_jsonl(
        path,
        [
            {"type": "summary", "summary": "x"},
            {
                "type": "user",
                "sessionId": "s1",
                "cwd": cwd,
                "timestamp": "2026-12-01T10:00:00Z",
                "message": {"role": "user", "content": "<command-name>/clear</command-name>"},
            },
            {
                "type": "user",
                "sessionId": "s1",
                "cwd": cwd,
                "timestamp": "2026-12-01T10:01:00Z",
                "message": {"role": "user", "content": "Postanowiłem, że testy piszemy w pytest."},
            },
            {
                "type": "assistant",
                "sessionId": "s1",
                "message": {
                    "role": "assistant",
                    "content": [
                        {"type": "text", "text": "OK."},
                        {"type": "tool_use", "name": "Bash"},
                    ],
                },
            },
            {
                "type": "user",
                "sessionId": "s1",
                "message": {
                    "role": "user",
                    "content": [{"type": "tool_result", "content": "Wolę wyniki narzędzia"}],
                },
            },
            {
                "type": "user",
                "sessionId": "s1",
                "isMeta": True,
                "message": {"role": "user", "content": "Wolę meta"},
            },
        ],
    )


def codex_session(path: Path) -> Path:
    return write_jsonl(
        path,
        [
            {
                "timestamp": "2026-12-02T09:00:00Z",
                "type": "session_meta",
                "payload": {"id": "cx-1", "cwd": "/tmp/nic"},
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": "<environment_context>cwd</environment_context>",
                        }
                    ],
                },
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": "Nigdy nie commituj bez uruchomienia testów.",
                        }
                    ],
                },
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "Rozumiem."}],
                },
            },
        ],
    )


def gemini_session(path: Path) -> Path:
    return write(
        path,
        {
            "sessionId": "gm-1",
            "startTime": "2026-12-03T08:00:00Z",
            "messages": [
                {"type": "user", "content": "Używam Neovima jako edytora."},
                {"type": "gemini", "content": "Super."},
            ],
        },
    )


# ---------------------------------------------------------------------- czytniki


def test_formats_detected_and_read(tmp_path: Path) -> None:
    files = {
        ChatFormat.CHATGPT: chatgpt_export(tmp_path / "gpt" / "conversations.json"),
        ChatFormat.CLAUDE: claude_export(tmp_path / "claude" / "conversations.json"),
        ChatFormat.CLAUDE_CODE: claude_code_session(tmp_path / "cc" / "s1.jsonl", "/x"),
        ChatFormat.CODEX: codex_session(tmp_path / "codex" / "rollout-1.jsonl"),
        ChatFormat.GEMINI: gemini_session(tmp_path / "gem" / "session-1.json"),
    }
    for fmt, path in files.items():
        assert detect_format(path) == fmt
    (tmp_path / "inne.json").write_text("{}", encoding="utf-8")
    assert detect_format(tmp_path / "inne.json") is None

    convs = {c.format: c for c in read_paths([tmp_path])}
    assert set(convs) == set(files)

    gpt = convs[ChatFormat.CHATGPT]
    assert [t.role for t in gpt.turns] == ["user", "assistant", "user"]
    assert all("Porzucona" not in t.text and "ChatGPT" not in t.text for t in gpt.turns)

    code = convs[ChatFormat.CLAUDE_CODE]
    assert [t.text for t in code.user_turns] == ["Postanowiłem, że testy piszemy w pytest."]
    assert code.cwd == "/x" and code.title and code.title.startswith("Postanowiłem")

    codex = convs[ChatFormat.CODEX]
    assert codex.id == "cx-1" and len(codex.user_turns) == 1
    assert convs[ChatFormat.CLAUDE].user_turns[1].text == "I prefer short answers without emojis."
    assert convs[ChatFormat.GEMINI].turns[1].role == "assistant"


def test_local_sources(tmp_path: Path) -> None:
    (tmp_path / ".codex" / "sessions").mkdir(parents=True)
    assert local_sources(tmp_path) == [tmp_path / ".codex" / "sessions"]


# ---------------------------------------------------------------------- ekstrakcja


def conv(*user: str) -> Conversation:
    c = Conversation(ChatFormat.CLAUDE, "x", "x.json", "T")
    for text in user:
        c.turns.append(Turn("user", text))
        c.turns.append(Turn("assistant", "ok"))
    return c


def test_rules_extractor() -> None:
    ctx = ExtractionContext("Ja", project="Sklep Demo")
    found = RulesExtractor().extract(
        conv(
            "Wolę krótkie odpowiedzi. Napisz funkcję sortującą.",
            "Zdecydowaliśmy, że baza to PostgreSQL",
            "Czy wolisz spacje?",
            "```\nI prefer tabs\n```",
            "Zawsze uruchamiaj ruff przed commitem.",
            "Wolę krótkie odpowiedzi.",
            "x" * 5000 + " wolę coś",
        ),
        ctx,
    )
    by_kind = {c.kind: c for c in found}
    assert len(found) == 3
    assert by_kind[FactKind.PREFERENCE].content == "Wolę krótkie odpowiedzi."
    assert by_kind[FactKind.PREFERENCE].subject is None  # preferencje: profil
    assert by_kind[FactKind.DECISION].content == "Zdecydowaliśmy, że baza to PostgreSQL."
    assert by_kind[FactKind.DECISION].subject == "Sklep Demo"
    assert by_kind[FactKind.RULE].content.startswith("Zawsze uruchamiaj ruff")


FACT_DEFAULTS: dict[str, Any] = {
    "category": "other",
    "attribute": "",
    "value": "",
    "single_value": False,
    "durability": "permanent",
    "confidence": 0.9,
    "sensitive": False,
    "secret": False,
}


class FakeClient:
    """Udaje klienta Anthropic: ``beta.messages.parse`` i ``messages.parse``."""

    def __init__(self, facts: list[dict[str, Any]], stop: str = "end_turn") -> None:
        self.facts = [{**FACT_DEFAULTS, **f} for f in facts]
        self.stop = stop
        self.calls: list[dict[str, Any]] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self.parse))
        self.messages = SimpleNamespace(parse=self.parse)

    def parse(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        schema = kwargs["output_format"]
        parsed = schema.model_validate({"facts": self.facts}) if self.stop != "refusal" else None
        return SimpleNamespace(stop_reason=self.stop, parsed_output=parsed)


def test_claude_extractor_request_and_mapping() -> None:
    client = FakeClient(
        [
            {
                "content": "Użytkownik woli PostgreSQL.",
                "kind": "preference",
                "subject": "user",
                "subject_type": "person",
                "evidence": "wolę postgresa",
            },
            {
                "content": "Projekt Kosmos używa Rust.",
                "kind": "attribute",
                "subject": "Kosmos",
                "subject_type": "project",
                "evidence": "Kosmos jest w Rust",
            },
            {
                "content": "Coś.",
                "kind": "dziwne",
                "subject": "Ja",
                "subject_type": "",
                "evidence": "",
            },
        ]
    )
    extractor = ClaudeExtractor("claude-opus-5-5", client=client)
    ctx = ExtractionContext("Ja", None, ("Python",), ("person", "project"))
    found = extractor.extract(conv("Wolę postgresa", "Kosmos jest w Rust"), ctx)
    assert [c.subject for c in found] == [None, "Kosmos", None]
    assert found[1].subject_type == "project" and found[2].kind == FactKind.NOTE
    assert all(c.model for c in found)
    call = client.calls[0]
    assert call["model"] == "claude-opus-5-5" and call["fallbacks"] == "default"
    assert "Użytkownik: Wolę postgresa" in call["messages"][0]["content"]
    assert "Python" in call["messages"][0]["content"]


def test_claude_extractor_refusal_skipped() -> None:
    extractor = ClaudeExtractor(client=FakeClient([], stop="refusal"))
    assert extractor.extract(conv("Wolę coś"), ExtractionContext("Ja")) == []


def test_long_conversation_is_chunked() -> None:
    client = FakeClient([])
    extractor = ClaudeExtractor(client=client)
    long = conv(*["Wolę " + "a" * 3000 for _ in range(30)])
    extractor.extract(long, ExtractionContext("Ja"))
    assert len(client.calls) >= 2


# ---------------------------------------------------------------------- import


@pytest.fixture
def owner(svc: MemoryService) -> MemoryService:
    load_demo(svc)
    return svc


def importer(owner: MemoryService, extractor: Any = None) -> ChatImporter:
    agent = MemoryService(owner.store, owner.config, actor="agent:import-rules")
    return ChatImporter(GovernanceService(agent), extractor or RulesExtractor())


def test_import_creates_proposals_once(owner: MemoryService, tmp_path: Path) -> None:
    path = chatgpt_export(tmp_path / "conversations.json")
    report = importer(owner).run(read_paths([path]))
    assert report.conversations == 1 and report.results == {"proposed": 2}
    pending = owner.store.list_proposals([ProposalStatus.PENDING])
    contents = {p.payload["content"] for p in pending}
    assert contents == {"Wolę odpowiedzi po polsku.", "Zawsze używaj tabulatorów w Makefile."}
    proposal = pending[0]
    assert proposal.created_by == "agent:import-rules"
    assert proposal.payload["provenance"] == Provenance.USER_STATED
    assert proposal.payload["source"]["kind"] == "conversation"
    assert proposal.payload["source"]["uri"].endswith("#c1")

    again = importer(owner).run(read_paths([path]))
    assert again.known == 1 and again.conversations == 0
    forced = importer(owner).run(read_paths([path]), force=True)
    assert forced.results == {"already_proposed": 2}


def test_import_dry_run_writes_nothing(owner: MemoryService, tmp_path: Path) -> None:
    path = claude_export(tmp_path / "conversations.json")
    report = importer(owner).run(read_paths([path]), dry_run=True)
    assert len(report.preview) == 2
    assert owner.store.list_proposals() == []
    assert owner.store.get_chat_import("claude:conv-1") is None


def test_import_routes_to_project_by_cwd(owner: MemoryService, tmp_path: Path) -> None:
    project_dir = tmp_path / "sklep-demo"
    project_dir.mkdir()
    shop = owner.resolve_entity("Sklep Demo")
    owner.update_entity(shop.id, attributes={"path": str(project_dir)})
    path = claude_code_session(tmp_path / "s1.jsonl", str(project_dir))
    importer(owner).run(read_paths([path]))
    (proposal,) = owner.store.list_proposals()
    assert proposal.payload["subject_id"] == shop.id
    assert proposal.payload["kind"] == "decision"


def test_import_model_facts_and_new_subjects(owner: MemoryService, tmp_path: Path) -> None:
    client = FakeClient(
        [
            {
                "content": "Kosmos to gra w Rust.",
                "kind": "attribute",
                "subject": "Kosmos",
                "subject_type": "project",
                "evidence": "gra Kosmos",
            },
            {
                "content": "Hasło: password=supertajne123",
                "kind": "note",
                "subject": "user",
                "subject_type": "person",
                "evidence": "",
            },
        ]
    )
    report = importer(owner, ClaudeExtractor(client=client)).run(
        read_paths([claude_export(tmp_path / "c.json")])
    )
    assert report.results == {"proposed": 1} and len(report.errors) == 1
    (proposal,) = owner.store.list_proposals()
    assert proposal.payload["new_subject"]["name"] == "Kosmos"
    assert proposal.payload["provenance"] == Provenance.MODEL_INFERRED


def test_import_needs_profile(svc: MemoryService) -> None:
    with pytest.raises(CortexError, match="profilu"):
        importer(svc)


def test_cli_import_chats(tmp_path: Path) -> None:
    runner = CliRunner()
    db = str(tmp_path / "c.db")
    assert runner.invoke(app, ["--db", db, "demo"]).exit_code == 0
    path = str(codex_session(tmp_path / "rollout.jsonl"))
    dry = runner.invoke(app, ["--db", db, "import-chats", path, "--dry-run"])
    assert dry.exit_code == 0, dry.output
    assert "[rule] Ja: Nigdy nie commituj" in dry.output
    done = runner.invoke(app, ["--db", db, "import-chats", path])
    assert "Propozycje: 1" in done.output
    assert runner.invoke(app, ["--db", db, "import-chats"]).exit_code == 1
    bad = runner.invoke(app, ["--db", db, "import-chats", path, "-x", "nie"])
    assert bad.exit_code == 1
