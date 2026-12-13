"""Odczyt pamięci z kontrolą zakresów i wrażliwości (ARCHITECTURE.md §3.2, §7).

Z tej warstwy korzystają adaptery tylko do odczytu (MCP, podgląd kontekstu w CLI).
Reguły widoczności:

* obiekt musi pasować do jednego z dozwolonych zakresów (``project:*`` pasuje do prefiksu);
  brak listy zakresów oznacza wszystkie;
* ``restricted`` jest widoczne tylko wtedy, gdy jego zakres podano dosłownie
  (nie przez ``*`` i nie przez brak filtra);
* usunięte obiekty (tombstone) nie są widoczne;
* relacja jest widoczna tylko wtedy, gdy widać oba jej końce.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from cortex.ids import object_type_of
from cortex.models import (
    Entity,
    Fact,
    ObjectType,
    Relation,
    Revision,
    Sensitivity,
    Source,
    Status,
)
from cortex.service import AmbiguousError, CortexError, NotFoundError
from cortex.store.base import MemoryStore, RelatedItem, SearchFilters, SearchHit

ALL_SCOPES_PATTERN = "*"


class AccessError(CortexError):
    """Żądany zakres wykracza poza zakresy dozwolone dla tego połączenia."""


def scope_matches(scope: str, pattern: str) -> bool:
    if pattern == ALL_SCOPES_PATTERN:
        return True
    if pattern.endswith(":*"):
        return scope.startswith(pattern[:-1])
    return scope == pattern


def _covered(requested: str, allowed: Sequence[str]) -> bool:
    """Czy wzorzec ``requested`` mieści się w którymś z wzorców ``allowed``."""
    if requested == ALL_SCOPES_PATTERN:
        return ALL_SCOPES_PATTERN in allowed
    if requested.endswith(":*"):
        return any(a in (ALL_SCOPES_PATTERN, requested) for a in allowed)
    return any(scope_matches(requested, a) for a in allowed)


@dataclass(frozen=True)
class ScopeAccess:
    """Zestaw dozwolonych zakresów. ``None`` oznacza brak ograniczeń."""

    patterns: tuple[str, ...] | None = None

    @classmethod
    def of(cls, scopes: Sequence[str] | None) -> ScopeAccess:
        cleaned = tuple(dict.fromkeys(s.strip() for s in scopes or () if s.strip()))
        if not cleaned or ALL_SCOPES_PATTERN in cleaned:
            return cls(None)
        return cls(cleaned)

    def narrow(self, requested: Sequence[str] | None) -> ScopeAccess:
        """Zawęża dostęp do żądanych zakresów; wyjście poza dozwolone to błąd."""
        wanted = ScopeAccess.of(requested)
        if wanted.patterns is None:
            return self
        if self.patterns is not None:
            outside = [r for r in wanted.patterns if not _covered(r, self.patterns)]
            if outside:
                raise AccessError(
                    f"Zakresy {', '.join(outside)} są niedostępne dla tego połączenia. "
                    f"Dozwolone: {', '.join(self.patterns)}."
                )
        return wanted

    def allows_scope(self, scope: str) -> bool:
        return self.patterns is None or any(scope_matches(scope, p) for p in self.patterns)

    def allows(self, scope: str, sensitivity: Sensitivity, status: Status) -> bool:
        if status == Status.DELETED or not self.allows_scope(scope):
            return False
        if sensitivity == Sensitivity.RESTRICTED:
            return self.patterns is not None and scope in self.patterns
        return True

    def sql_scopes(self) -> list[str] | None:
        return list(self.patterns) if self.patterns is not None else None


@dataclass(frozen=True)
class EntityView:
    """Encja z tym, co o niej wiadomo, w granicach dostępu."""

    entity: Entity
    facts: list[Fact]
    relations: list[Relation]
    neighbors: dict[str, Entity]
    sources: dict[str, Source]
    history: list[Revision]


class MemoryReader:
    """Widok pamięci tylko do odczytu, ograniczony do dozwolonych zakresów."""

    def __init__(self, store: MemoryStore, access: ScopeAccess | None = None) -> None:
        self.store = store
        self.access = access or ScopeAccess()

    def narrow(self, scopes: Sequence[str] | None) -> MemoryReader:
        return MemoryReader(self.store, self.access.narrow(scopes))

    # ------------------------------------------------------------------ widoczność

    def visible_entity(self, entity: Entity | None) -> bool:
        return entity is not None and self.access.allows(
            entity.scope, entity.sensitivity, entity.status
        )

    def visible_fact(self, fact: Fact | None) -> bool:
        return fact is not None and self.access.allows(fact.scope, fact.sensitivity, fact.status)

    def visible_relation(self, relation: Relation | None) -> bool:
        if relation is None or relation.status == Status.DELETED:
            return False
        if not self.access.allows_scope(relation.scope):
            return False
        return self.visible_entity(self.store.get_entity(relation.source_id)) and (
            self.visible_entity(self.store.get_entity(relation.target_id))
        )

    # ------------------------------------------------------------------ encje

    def get_entity(self, entity_id: str) -> Entity | None:
        entity = self.store.get_entity(entity_id)
        return entity if self.visible_entity(entity) else None

    def resolve_entity(self, ref: str) -> Entity:
        """Encja po id albo dokładnej nazwie/aliasie, tylko spośród widocznych."""
        ref = ref.strip()
        if object_type_of(ref) == "entity":
            entity = self.get_entity(ref)
            if entity is None:
                raise NotFoundError(f"Nie znaleziono encji {ref!r}.")
            return entity
        found = [
            e
            for e in self.store.find_entities(ref, self.access.sql_scopes())
            if self.visible_entity(e)
        ]
        if not found:
            raise NotFoundError(f"Nie znaleziono encji o nazwie {ref!r}.")
        if len(found) > 1:
            options = ", ".join(f"{e.id} ({e.scope})" for e in found)
            raise AmbiguousError(f"Nazwa {ref!r} pasuje do kilku encji: {options}. Podaj id.")
        return found[0]

    def list_entities(self, entity_type: str | None = None, limit: int = 100) -> list[Entity]:
        rows = self.store.list_entities(entity_type, self.access.sql_scopes(), limit=limit)
        return [e for e in rows if self.visible_entity(e)]

    # ------------------------------------------------------------------ fakty

    def get_fact(self, fact_id: str) -> Fact | None:
        fact = self.store.get_fact(fact_id)
        return fact if self.visible_fact(fact) else None

    def facts_of(
        self,
        entity_id: str | None = None,
        statuses: Sequence[Status] = (Status.ACTIVE,),
        limit: int = 200,
    ) -> list[Fact]:
        rows = self.store.list_facts(entity_id, self.access.sql_scopes(), statuses, limit)
        return [f for f in rows if self.visible_fact(f)]

    # ------------------------------------------------------------------ relacje i graf

    def relations_of(self, entity_id: str) -> list[Relation]:
        return [r for r in self.store.list_relations(entity_id) if self.visible_relation(r)]

    def related(
        self, entity_id: str, relation_types: Sequence[str] | None = None, depth: int = 1
    ) -> list[RelatedItem]:
        """Sąsiedzi w grafie; ścieżki przez niewidoczne encje są odcinane."""
        reachable = {entity_id}
        result = []
        for item in self.store.related(entity_id, relation_types, depth):
            if item.parent_id not in reachable:
                continue
            relation = self.store.get_relation(item.via_relation_id)
            if relation is None or not self.access.allows_scope(relation.scope):
                continue
            if not self.visible_entity(self.store.get_entity(item.entity_id)):
                continue
            reachable.add(item.entity_id)
            result.append(item)
        return result

    # ------------------------------------------------------------------ źródła i historia

    def get_source(self, source_id: str) -> Source | None:
        return self.store.get_source(source_id)

    def history(self, object_id: str) -> list[Revision]:
        kind = object_type_of(object_id)
        visible = (
            (kind == "entity" and self.get_entity(object_id) is not None)
            or (kind == "fact" and self.get_fact(object_id) is not None)
            or (kind == "relation" and self.visible_relation(self.store.get_relation(object_id)))
        )
        if not visible:
            raise NotFoundError(f"Nie znaleziono obiektu {object_id!r}.")
        return self.store.list_revisions(object_id)

    def entity_view(
        self,
        ref: str,
        facts: bool = True,
        relations: bool = True,
        sources: bool = False,
        history: bool = False,
        fact_limit: int = 50,
    ) -> EntityView:
        entity = self.resolve_entity(ref)
        fact_list = self.facts_of(entity.id, limit=fact_limit) if facts else []
        rel_list = self.relations_of(entity.id) if relations else []
        neighbors: dict[str, Entity] = {}
        for rel in rel_list:
            other_id = rel.target_id if rel.source_id == entity.id else rel.source_id
            other = self.store.get_entity(other_id)
            if other is not None:
                neighbors[other.id] = other
        source_map: dict[str, Source] = {}
        if sources:
            for sid in {f.source_id for f in fact_list if f.source_id}:
                src = self.get_source(sid) if sid else None
                if src is not None:
                    source_map[src.id] = src
        return EntityView(
            entity=entity,
            facts=fact_list,
            relations=rel_list,
            neighbors=neighbors,
            sources=source_map,
            history=self.store.list_revisions(entity.id) if history else [],
        )

    # ------------------------------------------------------------------ wyszukiwanie

    def search(
        self,
        query: str,
        object_types: Sequence[ObjectType] | None = None,
        subtypes: Sequence[str] | None = None,
        statuses: Sequence[Status] = (Status.ACTIVE,),
        limit: int = 20,
    ) -> list[SearchHit]:
        filters = SearchFilters(
            scopes=self.access.sql_scopes(),
            object_types=object_types or [ObjectType.ENTITY, ObjectType.FACT],
            subtypes=subtypes,
            statuses=statuses,
            limit=limit * 3,
        )
        result = []
        for hit in self.store.search(query, filters):
            if hit.object_type == ObjectType.ENTITY:
                ok = self.get_entity(hit.object_id) is not None
            elif hit.object_type == ObjectType.FACT:
                ok = self.get_fact(hit.object_id) is not None
            else:
                ok = self.visible_relation(self.store.get_relation(hit.object_id))
            if ok:
                result.append(hit)
            if len(result) >= limit:
                break
        return result
