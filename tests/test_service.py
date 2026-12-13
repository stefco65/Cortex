from __future__ import annotations

import pytest

from cortex.models import ChangeType, FactKind, ObjectType, SourceKind, Status
from cortex.service import AmbiguousError, CortexError, MemoryService, NotFoundError
from cortex.store.base import SearchFilters


def test_entity_create_update_history(svc: MemoryService) -> None:
    e = svc.add_entity("project", "Cortex", summary="Pamięć", aliases=["ctx"])
    assert svc.resolve_entity("ctx").id == e.id
    assert svc.resolve_entity("  CORTEX ").id == e.id

    updated = svc.update_entity(e.id, summary="Pamięć dla AI", reason="doprecyzowanie")
    assert updated.version == 2
    revs = svc.history(e.id)
    assert [r.change for r in revs] == [ChangeType.CREATE, ChangeType.UPDATE]
    assert revs[0].snapshot is not None and revs[0].snapshot["summary"] == "Pamięć"
    assert revs[1].reason == "doprecyzowanie"
    # Brak zmian nie tworzy wersji.
    assert svc.update_entity(e.id, summary="Pamięć dla AI").version == 2


def test_entity_name_unique_per_scope(svc: MemoryService) -> None:
    svc.add_entity("project", "Alfa")
    with pytest.raises(CortexError):
        svc.add_entity("project", "alfa")
    other = svc.add_entity("project", "Alfa", scope="project:inny")
    with pytest.raises(AmbiguousError):
        svc.resolve_entity("Alfa")
    assert svc.resolve_entity(other.id).scope == "project:inny"
    with pytest.raises(CortexError):
        svc.update_entity(other.id, scope="global")


def test_secrets_are_rejected(svc: MemoryService) -> None:
    with pytest.raises(CortexError):
        svc.add_entity("resource", "db", attributes={"password": "hunter2"})
    with pytest.raises(CortexError):
        svc.add_entity("resource", "db", attributes={"conn": {"api_key": "x"}})
    ok = svc.add_entity("resource", "db", attributes={"secret_ref": "vault://db"})
    assert ok.attributes["secret_ref"] == "vault://db"


def test_unknown_references(svc: MemoryService) -> None:
    with pytest.raises(NotFoundError):
        svc.add_fact("brak", "coś")
    e = svc.add_entity("project", "P")
    with pytest.raises(NotFoundError):
        svc.add_fact(e.id, "x", source_id="src_nope")
    with pytest.raises(CortexError):
        svc.add_fact(e.id, "   ")


def test_fact_inherits_scope_and_links_entities(svc: MemoryService) -> None:
    p = svc.add_entity("project", "Sklep", scope="project:sklep")
    pg = svc.add_entity("technology", "PostgreSQL")
    src = svc.add_source(SourceKind.CONVERSATION, title="rozmowa")
    f = svc.add_fact(p.id, "Sklep używa PostgreSQL.", about=[pg.id, p.id], source_id=src.id)
    assert f.scope == "project:sklep"
    assert f.about_ids == [pg.id]
    assert [x.id for x in svc.list_facts(pg.id)] == [f.id]


def test_correct_keeps_id_and_history(svc: MemoryService) -> None:
    e = svc.add_entity("person", "Ja")
    f = svc.add_fact(e.id, "Mieszkam w Krakowie.")
    fixed = svc.correct_fact(f.id, "Mieszkam w Warszawie.", reason="pomyłka")
    assert fixed.id == f.id and fixed.version == 2
    revs = svc.history(f.id)
    assert [r.change for r in revs] == [ChangeType.CREATE, ChangeType.CORRECT]
    assert revs[0].snapshot is not None and "Krakowie" in revs[0].snapshot["content"]
    assert svc.search("Krakowie") == []
    assert svc.search("Warszawie")[0].object_id == f.id


def test_supersede_hides_old_fact(svc: MemoryService) -> None:
    p = svc.add_entity("project", "Sklep")
    old = svc.add_fact(p.id, "Sklep używa MySQL.", kind=FactKind.ATTRIBUTE)
    new = svc.supersede_fact(old.id, "Sklep używa PostgreSQL.")
    assert new.supersedes_id == old.id and new.valid_from is not None
    stale = svc.store.get_fact(old.id)
    assert stale is not None and stale.status == Status.SUPERSEDED
    assert stale.valid_to == new.valid_from
    assert [f.id for f in svc.list_facts(p.id)] == [new.id]
    assert {f.id for f in svc.list_facts(p.id, include_inactive=True)} == {old.id, new.id}
    assert svc.search("MySQL") == []
    assert svc.search("MySQL", SearchFilters(statuses=[Status.SUPERSEDED]))[0].object_id == old.id
    with pytest.raises(CortexError):
        svc.correct_fact(old.id, "x")


def test_archive_restore(svc: MemoryService) -> None:
    e = svc.add_entity("tool", "Docker")
    svc.archive(e.id)
    assert svc.list_entities() == []
    assert svc.search("Docker") == []
    svc.restore(e.id, reason="wraca")
    assert [x.name for x in svc.list_entities()] == ["Docker"]
    with pytest.raises(CortexError):
        svc.restore(e.id)


def test_delete_scrubs_content_everywhere(svc: MemoryService) -> None:
    e = svc.add_entity("person", "Ja")
    f = svc.add_fact(e.id, "Tajny kod do sejfu to 1234.")
    svc.correct_fact(f.id, "Tajny kod do sejfu to 4321.")
    with pytest.raises(CortexError):
        svc.delete(e.id)  # encja ma fakty
    svc.delete(f.id, reason="RODO")
    gone = svc.store.get_fact(f.id)
    assert gone is not None and gone.status == Status.DELETED and gone.content == ""
    assert svc.search("sejfu", SearchFilters(statuses=list(Status))) == []
    revs = svc.history(f.id)
    assert all(r.snapshot is None for r in revs)
    assert revs[-1].change == ChangeType.DELETE and revs[-1].reason == "RODO"
    with pytest.raises(CortexError):
        svc.delete(f.id)


def test_delete_entity_removes_relations(svc: MemoryService) -> None:
    a = svc.add_entity("project", "A")
    b = svc.add_entity("tool", "B")
    r = svc.relate(a.id, "uses", b.id)
    svc.delete(b.id)
    rel = svc.store.get_relation(r.id)
    assert rel is not None and rel.status == Status.DELETED
    assert svc.related(a.id) == []
    # Nazwa usuniętej encji jest znów wolna.
    svc.add_entity("tool", "B")


def test_relations_and_graph(svc: MemoryService) -> None:
    me = svc.add_entity("person", "Ja")
    proj = svc.add_entity("project", "P", scope="project:p")
    db = svc.add_entity("resource", "DB", scope="work")
    host = svc.add_entity("environment", "Host")
    r1 = svc.relate("Ja", "owns", "P")
    assert r1.scope == "project:p"
    svc.relate(proj.id, "uses", db.id)
    svc.relate(db.id, "runs_on", host.id)
    with pytest.raises(CortexError):
        svc.relate(me.id, "owns", proj.id)
    with pytest.raises(ValueError):
        svc.relate(me.id, "likes", proj.id)
    with pytest.raises(CortexError):
        svc.relate(me.id, "owns", me.id)

    assert [i.entity_id for i in svc.related(me.id)] == [proj.id]
    deep = svc.related(me.id, depth=3)
    assert [(i.entity_id, i.depth) for i in deep] == [(proj.id, 1), (db.id, 2), (host.id, 3)]
    assert deep[2].parent_id == db.id
    # Kierunek "in": z hosta wstecz.
    back = svc.related(host.id, depth=1)
    assert back[0].entity_id == db.id and back[0].direction == "in"
    assert [i.entity_id for i in svc.related(me.id, ["owns"], depth=3)] == [proj.id]


def test_search_filters(svc: MemoryService) -> None:
    a = svc.add_entity("project", "Alfa", scope="project:alfa", summary="sklep z kawą")
    b = svc.add_entity("project", "Beta", scope="project:beta")
    svc.add_entity("technology", "Kawa Script")
    svc.add_fact(b.id, "Beta sprzedaje kawę ziarnistą.", kind=FactKind.STATE)
    svc.add_fact(a.id, "Alfa ma prywatną notatkę o kawie.", scope="private")

    def ids(**kw: object) -> list[str]:
        return [h.object_id for h in svc.search("kaw", SearchFilters(**kw))]  # type: ignore[arg-type]

    assert len(ids()) == 4
    assert len(ids(scopes=["project:*"])) == 2
    assert ids(scopes=["project:alfa"]) == [a.id]
    assert len(ids(object_types=[ObjectType.FACT])) == 2
    assert len(ids(subtypes=["state"])) == 1
    assert ids(scopes=["global"]) and all(
        h.scope == "global" for h in svc.search("kaw", SearchFilters(scopes=["global"]))
    )
    # Diakrytyki są ignorowane, a dopasowanie prefiksowe łapie odmianę.
    assert svc.search("prywatna notatke")
    assert svc.search("!!!") == []


def test_secret_ref_must_be_a_reference(svc: MemoryService) -> None:
    svc.add_entity("resource", "a", attributes={"secret_ref": "vault://kv/a"})
    svc.add_entity("resource", "b", attributes={"secret_ref": "env:DB_PASSWORD"})
    with pytest.raises(CortexError):
        svc.add_entity("resource", "c", attributes={"secret_ref": "hunter2"})
