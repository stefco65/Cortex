"""Interfejs magazynu. Rdzeń zależy tylko od tego protokołu, nie od SQLite."""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import Any, Protocol

from cortex.models import (
    AuditEntry,
    Conflict,
    ConflictStatus,
    Entity,
    Fact,
    Integration,
    ObjectType,
    Proposal,
    ProposalStatus,
    Relation,
    Revision,
    Source,
    Status,
)


@dataclass(frozen=True)
class SearchFilters:
    """Filtry wyszukiwania. Zakres z końcówką ``:*`` pasuje do prefiksu, np. ``project:*``."""

    scopes: Sequence[str] | None = None
    object_types: Sequence[ObjectType] | None = None
    subtypes: Sequence[str] | None = None
    statuses: Sequence[Status] = (Status.ACTIVE,)
    limit: int = 20


@dataclass(frozen=True)
class SearchHit:
    object_id: str
    object_type: ObjectType
    subtype: str
    scope: str
    status: Status
    title: str
    snippet: str
    score: float


@dataclass(frozen=True)
class RelatedItem:
    entity_id: str
    parent_id: str  # węzeł, z którego dotarliśmy do tej encji
    depth: int
    via_relation_id: str
    relation_type: str
    direction: str  # "out": parent -> encja, "in": encja -> parent


@dataclass
class Snapshot:
    """Pełny stan magazynu do eksportu i importu."""

    sources: list[Source] = field(default_factory=list)
    entities: list[Entity] = field(default_factory=list)
    facts: list[Fact] = field(default_factory=list)
    relations: list[Relation] = field(default_factory=list)
    revisions: list[Revision] = field(default_factory=list)
    proposals: list[Proposal] = field(default_factory=list)
    conflicts: list[Conflict] = field(default_factory=list)


class MemoryStore(Protocol):
    def transaction(self) -> AbstractContextManager[None]: ...

    def close(self) -> None: ...

    # Źródła
    def put_source(self, source: Source) -> None: ...
    def get_source(self, source_id: str) -> Source | None: ...

    # Encje
    def put_entity(self, entity: Entity) -> None: ...
    def get_entity(self, entity_id: str) -> Entity | None: ...
    def find_entities(self, name: str, scopes: Sequence[str] | None = None) -> list[Entity]: ...
    def list_entities(
        self,
        entity_type: str | None = None,
        scopes: Sequence[str] | None = None,
        statuses: Sequence[Status] = (Status.ACTIVE,),
        limit: int = 100,
    ) -> list[Entity]: ...

    # Fakty
    def put_fact(self, fact: Fact) -> None: ...
    def get_fact(self, fact_id: str) -> Fact | None: ...
    def list_facts(
        self,
        entity_id: str | None = None,
        scopes: Sequence[str] | None = None,
        statuses: Sequence[Status] = (Status.ACTIVE,),
        limit: int = 100,
    ) -> list[Fact]: ...

    # Relacje
    def put_relation(self, relation: Relation) -> None: ...
    def get_relation(self, relation_id: str) -> Relation | None: ...
    def list_relations(
        self, entity_id: str, statuses: Sequence[Status] = (Status.ACTIVE,)
    ) -> list[Relation]: ...

    # Historia
    def add_revision(self, revision: Revision) -> None: ...
    def list_revisions(self, object_id: str) -> list[Revision]: ...
    def scrub_revisions(self, object_id: str) -> None: ...

    # Propozycje i konflikty (etap 3)
    def put_proposal(self, proposal: Proposal) -> None: ...
    def get_proposal(self, proposal_id: str) -> Proposal | None: ...
    def list_proposals(
        self, statuses: Sequence[ProposalStatus] | None = None, limit: int = 100
    ) -> list[Proposal]: ...
    def put_conflict(self, conflict: Conflict) -> None: ...
    def get_conflict(self, conflict_id: str) -> Conflict | None: ...
    def list_conflicts(
        self,
        statuses: Sequence[ConflictStatus] | None = None,
        fact_id: str | None = None,
        limit: int = 100,
    ) -> list[Conflict]: ...

    # Integracje i audyt (etap 5)
    def put_integration(self, integration: Integration) -> None: ...
    def get_integration(self, name: str) -> Integration | None: ...
    def find_integration_by_token_hash(self, token_hash: str) -> Integration | None: ...
    def list_integrations(self) -> list[Integration]: ...
    def add_audit(self, entry: AuditEntry) -> None: ...
    def list_audit(
        self, actor: str | None = None, object_id: str | None = None, limit: int = 100
    ) -> list[AuditEntry]: ...

    # Wektory faktów (dodatek semantyczny)
    def put_embedding(
        self, object_id: str, model: str, version: int, vector: bytes, dim: int
    ) -> None: ...
    def list_embeddings(self, model: str) -> list[tuple[str, bytes]]: ...
    def stale_embeddings(self, model: str, limit: int = 10_000) -> list[Fact]: ...
    def prune_embeddings(self, model: str | None = None) -> int: ...
    def delete_embeddings(self, object_id: str | None = None) -> int: ...
    def embedding_stats(self) -> dict[str, int]: ...

    # Rejestr importu rozmów
    def get_chat_import(self, key: str) -> dict[str, Any] | None: ...
    def put_chat_import(
        self,
        key: str,
        fmt: str,
        title: str | None,
        content_hash: str,
        extractor: str,
        candidates: int,
        proposals: int,
    ) -> None: ...

    # Fakty po kluczu atrybutu i przechwytywanie w locie (ADR 0009)
    def facts_by_key(self, subject_id: str, key: str) -> list[Fact]: ...
    def facts_created(self, since: str, actor_prefix: str | None = None) -> list[Fact]: ...
    def add_capture(self, row: dict[str, Any]) -> None: ...
    def claim_capture(self, now: str, stale_before: str) -> dict[str, Any] | None: ...
    def finish_capture(
        self,
        capture_id: str,
        status: str,
        reason: str | None = None,
        extractor: str | None = None,
        result: dict[str, Any] | None = None,
        keep_text: bool = False,
    ) -> None: ...
    def list_captures(
        self, since: str | None = None, statuses: Sequence[str] = (), limit: int = 100
    ) -> list[dict[str, Any]]: ...
    def prune_captures(self, before: str) -> int: ...
    def get_setting(self, key: str) -> Any: ...
    def set_setting(self, key: str, value: Any) -> None: ...

    # Wyszukiwanie i graf
    def search(self, query: str, filters: SearchFilters | None = None) -> list[SearchHit]: ...
    def related(
        self,
        entity_id: str,
        relation_types: Sequence[str] | None = None,
        depth: int = 1,
    ) -> list[RelatedItem]: ...

    # Eksport / import
    def dump(self) -> Snapshot: ...
    def load(self, snapshot: Snapshot) -> None: ...
    def is_empty(self) -> bool: ...
