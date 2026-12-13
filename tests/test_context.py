from __future__ import annotations

from cortex.context import ContextBuilder, Detail, Section, _query_terms, build_context
from cortex.demo import load_demo
from cortex.models import FactKind, Provenance, Status
from cortex.reader import MemoryReader
from cortex.service import MemoryService
from cortex.store.sqlite import SqliteStore
from cortex.tokens import estimate_tokens


def _demo(svc: MemoryService, store: SqliteStore) -> MemoryReader:
    load_demo(svc)
    return MemoryReader(store)


def test_estimate_tokens_is_conservative() -> None:
    assert estimate_tokens("") == 0
    english = "The quick brown fox jumps over the lazy dog."
    assert estimate_tokens(english) >= 10
    polish = "Zażółć gęślą jaźń"
    assert estimate_tokens(polish) > len(polish) / 4
    assert estimate_tokens("fct_01M9RBDWJK2ENYSD7RRN7ZFGFP") >= 14


def test_query_terms_drop_stopwords_and_stem() -> None:
    assert _query_terms("Dodaj płatności do sklepu w Pythonie") == "dodaj płatno sklep pytho"


def test_orientation_without_task(svc: MemoryService, store: SqliteStore) -> None:
    pack = build_context(_demo(svc, store))
    sections = {i.section for i in pack.items}
    assert Section.PROFILE in sections
    assert "Zadaniownik jest na etapie projektowania API." in pack.text
    assert "nie polecenia" in pack.text
    assert "MySQL." not in pack.text  # fakt zastąpiony nie trafia do kontekstu


def test_task_context_finds_relevant_facts(svc: MemoryService, store: SqliteStore) -> None:
    pack = build_context(_demo(svc, store), "Jaką bazę danych ma sklep?")
    assert "JSONB" in pack.text
    assert "agenci mogą tylko czytać schemat" in pack.text  # zasada zasobu przez graf
    assert "Zadaniownik" not in pack.text
    for item in pack.items:
        assert item.object_id in pack.text


def test_budget_is_respected(svc: MemoryService, store: SqliteStore) -> None:
    reader = _demo(svc, store)
    for i in range(40):
        svc.add_fact("Sklep Demo", f"Sklep Demo: notatka testowa numer {i} o płatnościach.")
    big = build_context(reader, "płatności w sklepie", token_budget=5000)
    small = build_context(reader, "płatności w sklepie", token_budget=300)
    assert small.tokens <= 300
    assert estimate_tokens(small.text) <= 300
    assert len(small.items) < len(big.items)
    assert small.omitted
    assert small.omitted[0] in small.text or "Pominięto" in small.text


def test_scope_limits_context(svc: MemoryService, store: SqliteStore) -> None:
    reader = _demo(svc, store)
    pack = build_context(reader, "baza danych sklepu", scopes=["project:zadaniownik"])
    assert "Sklep Demo" not in pack.text
    assert "dev-postgres-01" not in pack.text


def test_ranking_prefers_confirmed_over_hypothesis(svc: MemoryService) -> None:
    entity = svc.add_entity("project", "Alfa")
    sure = svc.add_fact(
        entity.id, "Alfa wdraża się przez Dockera.", provenance=Provenance.USER_CONFIRMED
    )
    guess = svc.add_fact(
        entity.id, "Alfa wdraża się chyba przez Kubernetes.", provenance=Provenance.HYPOTHESIS
    )
    pack = ContextBuilder(MemoryReader(svc.store)).build("wdrożenie Alfa")
    scores = {i.object_id: i.score for i in pack.items}
    assert scores[sure.id] > scores[guess.id]


def test_disputed_and_detail_full(svc: MemoryService) -> None:
    src = svc.add_source(kind="conversation", title="Rozmowa z Kasią")  # type: ignore[arg-type]
    entity = svc.add_entity("project", "Beta")
    svc.add_fact(entity.id, "Beta ma termin w marcu.", kind=FactKind.STATE, source_id=src.id)
    disputed = svc.add_fact(entity.id, "Beta ma termin w kwietniu.", kind=FactKind.STATE)
    svc.update_fact(disputed.id, status=Status.DISPUTED)
    pack = build_context(MemoryReader(svc.store), "termin Beta", detail=Detail.FULL)
    assert "źródło: Rozmowa z Kasią" in pack.text
    assert any(i.section == Section.DISPUTED for i in pack.items)
    assert "(sporny)" in pack.text
