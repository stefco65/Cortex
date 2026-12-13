"""Usługi rdzenia: walidacja, wersjonowanie i operacje na pamięci (ARCHITECTURE.md §3.3).

Każda zmiana encji, faktu lub relacji tworzy rewizję w tej samej transakcji.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from cortex.config import Config
from cortex.ids import new_id, object_type_of
from cortex.models import (
    ChangeType,
    Entity,
    Fact,
    FactKind,
    ObjectType,
    Provenance,
    Relation,
    Revision,
    Sensitivity,
    Source,
    SourceKind,
    Status,
    Versioned,
    now,
)
from cortex.store.base import MemoryStore, RelatedItem, SearchFilters, SearchHit

# Klucze atrybutów, które wyglądają na sekrety. Dozwolone są tylko referencje (`secret_ref`).
_SECRET_KEY = re.compile(
    r"(password|passwd|pwd|token|api[_-]?key|secret|private[_-]?key|credential)", re.I
)
_ALLOWED_SECRET_KEYS = {"secret_ref", "access_policy_ref"}
_SECRET_REF = re.compile(r"^([a-z][a-z0-9+.-]*://\S+|(env|keychain|file):[\w./-]+)$")

_OBJECT_TYPES: dict[type[Versioned], ObjectType] = {
    Entity: ObjectType.ENTITY,
    Fact: ObjectType.FACT,
    Relation: ObjectType.RELATION,
}


NOT_DELETED = [s for s in Status if s != Status.DELETED]


class CortexError(Exception):
    """Błąd zgłaszany użytkownikowi (np. w CLI) bez śladu stosu."""


class NotFoundError(CortexError):
    pass


class AmbiguousError(CortexError):
    pass


def _check_attributes(attributes: dict[str, Any], path: str = "") -> None:
    for key, value in attributes.items():
        full = f"{path}{key}"
        if key not in _ALLOWED_SECRET_KEYS and _SECRET_KEY.search(key):
            raise CortexError(
                f"Atrybut {full!r} wygląda na sekret. Cortex nie przechowuje sekretów: "
                "zapisz referencję w 'secret_ref' (np. vault://...)."
            )
        if key == "secret_ref" and not (isinstance(value, str) and _SECRET_REF.match(value)):
            raise CortexError(
                f"{full!r} musi być referencją, np. vault://ścieżka, op://sejf/pozycja, "
                "env:NAZWA_ZMIENNEJ albo keychain:nazwa."
            )
        if isinstance(value, dict):
            _check_attributes(value, f"{full}.")


class MemoryService:
    """Jedyny punkt zapisu do pamięci; CLI, MCP i panel korzystają z tej klasy."""

    def __init__(self, store: MemoryStore, config: Config, actor: str = "user") -> None:
        self.store = store
        self.config = config
        self.actor = actor

    # ------------------------------------------------------------------ wspólne

    def _record(
        self,
        obj: Versioned,
        change: ChangeType,
        reason: str | None = None,
    ) -> None:
        self.store.add_revision(
            Revision(
                id=new_id("revision"),
                object_id=obj.id,
                object_type=_OBJECT_TYPES[type(obj)],
                version=obj.version,
                change=change,
                snapshot=None if obj.status == Status.DELETED else obj.model_dump(mode="json"),
                actor=self.actor,
                reason=reason,
                at=obj.updated_at,
            )
        )

    def _bump(self, obj: Versioned, **changes: Any) -> None:
        for key, value in changes.items():
            setattr(obj, key, value)
        obj.version += 1
        obj.updated_at = now()

    def _put(self, obj: Versioned) -> None:
        if isinstance(obj, Entity):
            self.store.put_entity(obj)
        elif isinstance(obj, Fact):
            self.store.put_fact(obj)
        else:
            self.store.put_relation(obj)

    def get(self, object_id: str) -> Versioned:
        kind = object_type_of(object_id)
        obj: Versioned | None = None
        if kind == "entity":
            obj = self.store.get_entity(object_id)
        elif kind == "fact":
            obj = self.store.get_fact(object_id)
        elif kind == "relation":
            obj = self.store.get_relation(object_id)
        if obj is None:
            raise NotFoundError(f"Nie znaleziono obiektu {object_id!r}.")
        return obj

    def history(self, object_id: str) -> list[Revision]:
        self.get(object_id)
        return self.store.list_revisions(object_id)

    def archive(self, object_id: str, reason: str | None = None) -> Versioned:
        obj = self.get(object_id)
        if obj.status in (Status.ARCHIVED, Status.DELETED):
            raise CortexError(f"{object_id} ma już status {obj.status}.")
        with self.store.transaction():
            self._bump(obj, status=Status.ARCHIVED)
            self._put(obj)
            self._record(obj, ChangeType.ARCHIVE, reason)
        return obj

    def restore(self, object_id: str, reason: str | None = None) -> Versioned:
        obj = self.get(object_id)
        if obj.status != Status.ARCHIVED:
            raise CortexError(f"Przywrócić można tylko zarchiwizowany obiekt ({obj.status}).")
        with self.store.transaction():
            self._bump(obj, status=Status.ACTIVE)
            self._put(obj)
            self._record(obj, ChangeType.RESTORE, reason)
        return obj

    def delete(self, object_id: str, reason: str | None = None) -> Versioned:
        """Twarde usunięcie treści (D-5): zostaje tombstone i historia zmian bez treści."""
        obj = self.get(object_id)
        if obj.status == Status.DELETED:
            raise CortexError(f"{object_id} jest już usunięty.")
        with self.store.transaction():
            if isinstance(obj, Entity):
                if self.store.list_facts(entity_id=obj.id, statuses=NOT_DELETED, limit=1):
                    raise CortexError(
                        "Encja ma fakty. Usuń je albo zarchiwizuj encję zamiast usuwać."
                    )
                for relation in self.store.list_relations(obj.id, statuses=NOT_DELETED):
                    self.delete(relation.id, reason="usunięcie encji")
                self._bump(
                    obj,
                    status=Status.DELETED,
                    name=f"[usunięto {obj.id}]",
                    aliases=[],
                    summary=None,
                    attributes={},
                )
            elif isinstance(obj, Fact):
                self._bump(obj, status=Status.DELETED, content="", about_ids=[])
            else:
                self._bump(obj, status=Status.DELETED)
            self._put(obj)
            self.store.scrub_revisions(obj.id)
            if isinstance(obj, Fact):
                self.store.delete_embeddings(obj.id)  # wektor też niesie treść
            self._record(obj, ChangeType.DELETE, reason)
        return obj

    # ------------------------------------------------------------------ źródła

    def add_source(
        self,
        kind: SourceKind,
        uri: str | None = None,
        title: str | None = None,
        excerpt: str | None = None,
        content_hash: str | None = None,
    ) -> Source:
        source = Source(
            id=new_id("source"),
            kind=kind,
            uri=uri,
            title=title,
            excerpt=excerpt,
            content_hash=content_hash,
            captured_by=self.actor,
        )
        self.store.put_source(source)
        return source

    def _check_source(self, source_id: str | None) -> None:
        if source_id and self.store.get_source(source_id) is None:
            raise NotFoundError(f"Nie znaleziono źródła {source_id!r}.")

    # ------------------------------------------------------------------ encje

    def resolve_entity(self, ref: str, scopes: Sequence[str] | None = None) -> Entity:
        """Encja po identyfikatorze albo dokładnej nazwie/aliasie."""
        if object_type_of(ref) == "entity":
            entity = self.store.get_entity(ref)
            if entity is None:
                raise NotFoundError(f"Nie znaleziono encji {ref!r}.")
            return entity
        found = self.store.find_entities(ref, scopes)
        if not found:
            raise NotFoundError(f"Nie znaleziono encji o nazwie {ref!r}.")
        if len(found) > 1:
            options = ", ".join(f"{e.id} ({e.scope})" for e in found)
            raise AmbiguousError(f"Nazwa {ref!r} pasuje do kilku encji: {options}. Podaj id.")
        return found[0]

    def add_entity(
        self,
        type: str,
        name: str,
        summary: str | None = None,
        aliases: Sequence[str] = (),
        scope: str = "global",
        sensitivity: Sensitivity = Sensitivity.NORMAL,
        attributes: dict[str, Any] | None = None,
        reason: str | None = None,
    ) -> Entity:
        attrs = attributes or {}
        _check_attributes(attrs)
        entity = Entity(
            id=new_id("entity"),
            type=self.config.check_entity_type(type),
            name=name.strip(),
            summary=summary,
            aliases=list(dict.fromkeys(a.strip() for a in aliases if a.strip())),
            scope=scope,
            sensitivity=sensitivity,
            attributes=attrs,
            created_by=self.actor,
        )
        if self.store.find_entities(entity.name, [entity.scope]):
            raise CortexError(f"Encja {entity.name!r} już istnieje w zakresie {entity.scope}.")
        with self.store.transaction():
            self.store.put_entity(entity)
            self._record(entity, ChangeType.CREATE, reason)
        return entity

    def update_entity(self, entity_id: str, reason: str | None = None, **changes: Any) -> Entity:
        """Zmienia pola encji: name, summary, aliases, scope, sensitivity, attributes, type."""
        entity = self.resolve_entity(entity_id)
        if entity.status == Status.DELETED:
            raise CortexError("Nie można edytować usuniętej encji.")
        allowed = {"name", "summary", "aliases", "scope", "sensitivity", "attributes", "type"}
        unknown = set(changes) - allowed
        if unknown:
            raise CortexError(f"Nie można zmienić pól: {', '.join(sorted(unknown))}.")
        if "type" in changes:
            self.config.check_entity_type(changes["type"])
        if "attributes" in changes:
            _check_attributes(changes["attributes"])
        changes = {k: v for k, v in changes.items() if getattr(entity, k) != v}
        if not changes:
            return entity
        if "name" in changes or "scope" in changes:
            name = changes.get("name", entity.name)
            scope = changes.get("scope", entity.scope)
            clash = [e for e in self.store.find_entities(name, [scope]) if e.id != entity.id]
            if clash:
                raise CortexError(f"Encja {name!r} już istnieje w zakresie {scope}.")
        with self.store.transaction():
            self._bump(entity, **changes)
            self.store.put_entity(entity)
            self._record(entity, ChangeType.UPDATE, reason)
        return entity

    def list_entities(
        self,
        entity_type: str | None = None,
        scopes: Sequence[str] | None = None,
        include_inactive: bool = False,
        limit: int = 100,
    ) -> list[Entity]:
        statuses = NOT_DELETED if include_inactive else [Status.ACTIVE]
        return self.store.list_entities(entity_type, scopes, statuses, limit)

    # ------------------------------------------------------------------ fakty

    def add_fact(
        self,
        subject: str,
        content: str,
        kind: FactKind = FactKind.NOTE,
        about: Sequence[str] = (),
        scope: str | None = None,
        sensitivity: Sensitivity | None = None,
        provenance: Provenance = Provenance.USER_STATED,
        source_id: str | None = None,
        valid_from: datetime | None = None,
        status: Status = Status.ACTIVE,
        reason: str | None = None,
        key: str | None = None,
    ) -> Fact:
        """Nowy fakt. Domyślnie dziedziczy zakres i wrażliwość encji głównej."""
        content = content.strip()
        if not content:
            raise CortexError("Treść faktu nie może być pusta.")
        subj = self.resolve_entity(subject)
        about_ids = [self.resolve_entity(a).id for a in about]
        self._check_source(source_id)
        fact = Fact(
            id=new_id("fact"),
            kind=kind,
            content=content,
            subject_id=subj.id,
            about_ids=[a for a in dict.fromkeys(about_ids) if a != subj.id],
            scope=scope or subj.scope,
            sensitivity=sensitivity or subj.sensitivity,
            provenance=provenance,
            source_id=source_id,
            valid_from=valid_from,
            status=status,
            created_by=self.actor,
            key=key or None,
        )
        with self.store.transaction():
            self.store.put_fact(fact)
            self._record(fact, ChangeType.CREATE, reason)
        return fact

    def _active_fact(self, fact_id: str) -> Fact:
        fact = self.store.get_fact(fact_id)
        if fact is None:
            raise NotFoundError(f"Nie znaleziono faktu {fact_id!r}.")
        if fact.status in (Status.DELETED, Status.SUPERSEDED):
            raise CortexError(f"Fakt {fact_id} ma status {fact.status} i nie można go zmienić.")
        return fact

    def correct_fact(
        self,
        fact_id: str,
        content: str,
        reason: str | None = None,
        source_id: str | None = None,
    ) -> Fact:
        """Korekta: fakt był błędny od początku. Ten sam id, nowa wersja."""
        fact = self._active_fact(fact_id)
        self._check_source(source_id)
        with self.store.transaction():
            self._bump(fact, content=content.strip(), source_id=source_id or fact.source_id)
            self.store.put_fact(fact)
            self._record(fact, ChangeType.CORRECT, reason)
        return fact

    def update_fact(self, fact_id: str, reason: str | None = None, **changes: Any) -> Fact:
        """Zmiana metadanych faktu (kind, scope, sensitivity, provenance, status, ważność)."""
        fact = self._active_fact(fact_id)
        allowed = {"kind", "scope", "sensitivity", "provenance", "status", "valid_from", "valid_to"}
        unknown = set(changes) - allowed
        if unknown:
            raise CortexError(f"Nie można zmienić pól: {', '.join(sorted(unknown))}.")
        if changes.get("status") in (Status.DELETED, Status.SUPERSEDED):
            raise CortexError("Do usunięcia i zastąpienia służą osobne operacje.")
        changes = {k: v for k, v in changes.items() if getattr(fact, k) != v}
        if not changes:
            return fact
        with self.store.transaction():
            self._bump(fact, **changes)
            self.store.put_fact(fact)
            self._record(fact, ChangeType.UPDATE, reason)
        return fact

    def supersede_fact(
        self,
        fact_id: str,
        content: str,
        reason: str | None = None,
        source_id: str | None = None,
        provenance: Provenance | None = None,
    ) -> Fact:
        """Zastąpienie: świat się zmienił (np. MySQL → PostgreSQL). Nowy fakt, stary w historii."""
        old = self._active_fact(fact_id)
        self._check_source(source_id)
        with self.store.transaction():
            moment = now()
            new = Fact(
                id=new_id("fact"),
                kind=old.kind,
                content=content.strip(),
                subject_id=old.subject_id,
                about_ids=old.about_ids,
                scope=old.scope,
                sensitivity=old.sensitivity,
                provenance=provenance or old.provenance,
                source_id=source_id,
                valid_from=moment,
                supersedes_id=old.id,
                key=old.key,
                created_by=self.actor,
                created_at=moment,
                updated_at=moment,
            )
            self.store.put_fact(new)
            self._record(new, ChangeType.CREATE, reason)
            self._bump(old, status=Status.SUPERSEDED, valid_to=moment)
            self.store.put_fact(old)
            self._record(old, ChangeType.SUPERSEDE, reason or f"zastąpiony przez {new.id}")
        return new

    def list_facts(
        self,
        entity: str | None = None,
        scopes: Sequence[str] | None = None,
        include_inactive: bool = False,
        limit: int = 100,
    ) -> list[Fact]:
        entity_id = self.resolve_entity(entity).id if entity else None
        statuses = NOT_DELETED if include_inactive else [Status.ACTIVE]
        return self.store.list_facts(entity_id, scopes, statuses, limit)

    # ------------------------------------------------------------------ relacje

    def relate(
        self,
        source: str,
        relation_type: str,
        target: str,
        scope: str | None = None,
        provenance: Provenance = Provenance.USER_STATED,
        source_ref_id: str | None = None,
        reason: str | None = None,
    ) -> Relation:
        src = self.resolve_entity(source)
        dst = self.resolve_entity(target)
        if src.id == dst.id:
            raise CortexError("Relacja musi łączyć dwie różne encje.")
        self.config.check_relation_type(relation_type)
        self._check_source(source_ref_id)
        for existing in self.store.list_relations(src.id):
            if (existing.source_id, existing.target_id, existing.type) == (
                src.id,
                dst.id,
                relation_type,
            ):
                raise CortexError(f"Taka relacja już istnieje: {existing.id}.")
        relation = Relation(
            id=new_id("relation"),
            source_id=src.id,
            target_id=dst.id,
            type=relation_type,
            scope=scope or (dst.scope if src.scope == "global" else src.scope),
            provenance=provenance,
            source_ref_id=source_ref_id,
            created_by=self.actor,
        )
        with self.store.transaction():
            self.store.put_relation(relation)
            self._record(relation, ChangeType.CREATE, reason)
        return relation

    def relations_of(self, entity: str, include_inactive: bool = False) -> list[Relation]:
        statuses = NOT_DELETED if include_inactive else [Status.ACTIVE]
        return self.store.list_relations(self.resolve_entity(entity).id, statuses)

    def related(
        self, entity: str, relation_types: Sequence[str] | None = None, depth: int = 1
    ) -> list[RelatedItem]:
        return self.store.related(self.resolve_entity(entity).id, relation_types, depth)

    # ------------------------------------------------------------------ wyszukiwanie

    def search(self, query: str, filters: SearchFilters | None = None) -> list[SearchHit]:
        return self.store.search(query, filters)
