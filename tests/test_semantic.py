"""Deduplikacja semantyczna z podmienionym modelem (bez pobierania prawdziwego modelu)."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest
from typer.testing import CliRunner

from cortex.cli import app
from cortex.config import Config
from cortex.demo import load_demo
from cortex.governance import GovernanceService, normalize
from cortex.models import FactKind
from cortex.semantic import (
    SemanticError,
    SemanticIndex,
    SemanticSettings,
    set_embedder_factory,
)
from cortex.service import MemoryService
from cortex.store.sqlite import SqliteStore

DIM = 64
# Wspólne „znaczenia” dla różnych słów: tak model widzi parafrazy.
CONCEPTS = {
    "lubi": "like",
    "preferuje": "like",
    "woli": "like",
    "uwielbia": "like",
    "kawe": "coffee",
    "espresso": "coffee",
    "ciemny": "dark",
    "ciemnego": "dark",
    "ciemnym": "dark",
    "nocny": "dark",
    "motyw": "theme",
    "motywu": "theme",
    "tryb": "theme",
    "trybu": "theme",
    "trybem": "theme",
    "edytorze": "editor",
    "edytora": "editor",
    "ide": "editor",
    "redis": "cache",
    "memcached": "cache",
    "sklep": "shop",
    "sklepu": "shop",
    "trzyma": "keep",
    "przechowuje": "keep",
}


class FakeEmbedder:
    def __init__(self, model: str) -> None:
        self.model = model
        self.calls = 0

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls += 1
        result = []
        for text in texts:
            vector = [0.0] * DIM
            for word in normalize(text).split():
                if len(word) < 3:
                    continue
                key = CONCEPTS.get(word, word)
                slot = int(hashlib.md5(key.encode()).hexdigest(), 16) % DIM
                vector[slot] += 1.0
            norm = math.sqrt(sum(v * v for v in vector)) or 1.0
            result.append([v / norm for v in vector])
        return result


@pytest.fixture
def fake() -> Iterator[list[FakeEmbedder]]:
    made: list[FakeEmbedder] = []

    def factory(settings: SemanticSettings, offline: bool) -> FakeEmbedder:
        embedder = FakeEmbedder(settings.model)
        made.append(embedder)
        return embedder

    set_embedder_factory(factory)
    yield made
    set_embedder_factory(None)


@pytest.fixture
def config() -> Config:
    return Config(db_path=Path(":memory:"), extra={"semantic": {"duplicate": 0.8, "similar": 0.6}})


@pytest.fixture
def owner(store: SqliteStore, config: Config) -> MemoryService:
    svc = MemoryService(store, config, actor="test")
    load_demo(svc)
    svc.add_fact("Ja", "Ja lubi ciemny motyw w edytorze.", kind=FactKind.PREFERENCE)
    return svc


def agent(owner: MemoryService) -> GovernanceService:
    return GovernanceService(MemoryService(owner.store, owner.config, actor="agent:test"))


def test_disabled_until_indexed(owner: MemoryService, fake: list[FakeEmbedder]) -> None:
    gov = agent(owner)
    assert gov.semantic is None
    result = gov.propose_fact("Ja", "Ja preferuje nocny tryb edytora.", FactKind.PREFERENCE)
    assert result.duplicates == []  # leksykalnie zbyt różne
    assert not fake  # model nie był nawet wczytany


def test_paraphrase_detected_after_index(owner: MemoryService, fake: list[FakeEmbedder]) -> None:
    index = SemanticIndex.build(owner.store, owner.config)
    assert index.sync() >= 1
    assert index.sync() == 0  # nic nieaktualnego
    gov = agent(owner)
    result = gov.propose_fact("Ja", "Ja preferuje nocny tryb edytora.", FactKind.PREFERENCE)
    assert result.duplicates, result
    match = result.duplicates[0]
    assert match["content"] == "Ja lubi ciemny motyw w edytorze."
    assert match["semantic"] is not None and match["semantic"] >= 0.8


def test_semantic_similar_is_flagged_not_conflict(
    owner: MemoryService, fake: list[FakeEmbedder]
) -> None:
    owner.add_fact("Sklep Demo", "Sklep Demo trzyma sesje w Redis.", kind=FactKind.STATE)
    SemanticIndex.build(owner.store, owner.config).sync()
    gov = agent(owner)
    result = gov.propose_fact(
        "Sklep Demo",
        "Demo sklepu przechowuje sesje w Memcached od wczoraj na nowym serwerze.",
        FactKind.STATE,
    )
    assert not result.possible_conflicts  # sam model nie przesądza o sprzeczności
    assert [m["content"] for m in result.similar] == ["Sklep Demo trzyma sesje w Redis."]


def test_index_follows_changes(owner: MemoryService, fake: list[FakeEmbedder]) -> None:
    index = SemanticIndex.build(owner.store, owner.config)
    index.sync()
    model = index.settings.model
    before = owner.store.embedding_stats()[model]
    fact = owner.add_fact("Python", "Python lubi kawe espresso.")
    owner.correct_fact(fact.id, "Python lubi espresso.")
    assert any(f.id == fact.id for f in owner.store.stale_embeddings(model))
    index.sync()
    assert owner.store.embedding_stats()[model] == before + 1
    owner.delete(fact.id)
    assert owner.store.embedding_stats()[model] == before  # wektor też usunięty
    archived = owner.list_facts("Ja")[0]
    owner.archive(archived.id)
    index.sync()
    assert owner.store.embedding_stats()[model] == before - 1


def test_respects_scopes(owner: MemoryService, fake: list[FakeEmbedder]) -> None:
    from cortex.reader import MemoryReader, ScopeAccess

    owner.add_fact("Zadaniownik", "Zadaniownik trzyma cache w Redis.", kind=FactKind.STATE)
    SemanticIndex.build(owner.store, owner.config).sync()
    narrow = MemoryReader(owner.store, ScopeAccess.of(["project:sklep-demo"]))
    gov = GovernanceService(MemoryService(owner.store, owner.config, actor="agent:test"), narrow)
    result = gov.propose_fact("Sklep Demo", "Sklep Demo trzyma cache w Memcached.", FactKind.STATE)
    texts = [m["content"] for m in result.possible_conflicts + result.duplicates + result.similar]
    assert "Zadaniownik trzyma cache w Redis." not in texts


def test_model_failure_falls_back_to_lexical(owner: MemoryService) -> None:
    def broken(settings: SemanticSettings, offline: bool) -> FakeEmbedder:
        raise SemanticError("brak modelu")

    owner.store.put_embedding(
        owner.list_facts("Ja")[0].id, SemanticSettings().model, 1, b"\0" * 8, 2
    )
    set_embedder_factory(broken)
    try:
        gov = agent(owner)
        assert gov.semantic is None
        result = gov.propose_fact("Ja", "Coś zupełnie nowego o kawie.", FactKind.NOTE)
        assert result.status == "proposed"
    finally:
        set_embedder_factory(None)


def test_cli_index_status_off(tmp_path: Path, fake: list[FakeEmbedder]) -> None:
    runner = CliRunner()
    db = str(tmp_path / "c.db")
    assert runner.invoke(app, ["--db", db, "demo"]).exit_code == 0
    status = runner.invoke(app, ["--db", db, "semantic", "status"])
    assert "wyłączona" in status.output
    built = runner.invoke(app, ["--db", db, "semantic", "index"])
    assert built.exit_code == 0, built.output
    assert "Deduplikacja semantyczna działa" in built.output
    assert "włączona" in runner.invoke(app, ["--db", db, "semantic", "status"]).output
    off = runner.invoke(app, ["--db", db, "semantic", "off"])
    assert off.exit_code == 0 and "Usunięto" in off.output
    assert "wyłączona" in runner.invoke(app, ["--db", db, "semantic", "status"]).output
