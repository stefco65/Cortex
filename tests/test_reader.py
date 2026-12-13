from __future__ import annotations

import pytest

from cortex.models import Sensitivity
from cortex.reader import AccessError, MemoryReader, ScopeAccess
from cortex.service import MemoryService, NotFoundError
from cortex.store.sqlite import SqliteStore


@pytest.fixture
def mem(svc: MemoryService) -> MemoryService:
    me = svc.add_entity("person", "Ja")
    shop = svc.add_entity("project", "Sklep", scope="project:sklep")
    vault = svc.add_entity("resource", "Sejf", scope="private", sensitivity=Sensitivity.RESTRICTED)
    work = svc.add_entity("resource", "Baza firmowa", scope="work")
    svc.add_fact(shop.id, "Sklep używa PostgreSQL.")
    svc.add_fact(vault.id, "Sejf stoi w piwnicy.")
    svc.add_fact(work.id, "Baza firmowa działa na PostgreSQL.")
    svc.relate(me.id, "owns", shop.id)
    svc.relate(shop.id, "uses", work.id)
    svc.relate(me.id, "owns", vault.id)
    return svc


def test_scope_narrowing() -> None:
    allowed = ScopeAccess.of(["global", "project:*"])
    assert allowed.narrow(["project:sklep"]).patterns == ("project:sklep",)
    assert allowed.narrow(None) is allowed
    with pytest.raises(AccessError):
        allowed.narrow(["work"])
    with pytest.raises(AccessError):
        ScopeAccess.of(["project:sklep"]).narrow(["project:*"])
    assert ScopeAccess.of(["*"]).patterns is None
    assert ScopeAccess.of(None).narrow(["work"]).patterns == ("work",)


def test_restricted_requires_explicit_scope(mem: MemoryService, store: SqliteStore) -> None:
    everything = MemoryReader(store)
    with pytest.raises(NotFoundError):
        everything.resolve_entity("Sejf")
    assert not everything.search("piwnicy")
    explicit = everything.narrow(["private"])
    assert explicit.resolve_entity("Sejf").name == "Sejf"
    assert explicit.search("piwnicy")


def test_scope_filters_search_entities_and_graph(mem: MemoryService, store: SqliteStore) -> None:
    reader = MemoryReader(store, ScopeAccess.of(["global", "project:*"]))
    titles = {h.snippet for h in reader.search("postgresql")}
    assert any("Sklep" in t for t in titles)
    assert not any("firmowa" in t for t in titles)
    with pytest.raises(NotFoundError):
        reader.resolve_entity("Baza firmowa")

    me = reader.resolve_entity("Ja")
    related = reader.related(me.id, depth=3)
    names = {reader.get_entity(i.entity_id).name for i in related}  # type: ignore[union-attr]
    assert names == {"Sklep"}  # Baza firmowa (work) i Sejf (restricted) odcięte

    view = reader.entity_view("Sklep", sources=True, history=True)
    assert [r.type for r in view.relations] == ["owns"]
    assert view.history and view.facts


def test_history_respects_access(mem: MemoryService, store: SqliteStore) -> None:
    work = mem.resolve_entity("Baza firmowa")
    reader = MemoryReader(store, ScopeAccess.of(["global"]))
    with pytest.raises(NotFoundError):
        reader.history(work.id)
    assert MemoryReader(store).history(work.id)
