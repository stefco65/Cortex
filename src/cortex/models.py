"""Model domenowy Cortex (ARCHITECTURE.md §3)."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

SCOPE_PATTERN = re.compile(r"^(global|private|work|(project|org):[a-z0-9][a-z0-9._-]*)$")


def _check_scope(value: str) -> str:
    if not SCOPE_PATTERN.match(value):
        raise ValueError(
            f"Nieprawidłowy zakres {value!r}. Dozwolone: global, private, work, "
            "project:<slug>, org:<slug> (slug: małe litery, cyfry, . _ -)."
        )
    return value


Scope = Annotated[str, AfterValidator(_check_scope)]


def now() -> datetime:
    """Bieżący czas UTC z dokładnością do milisekund."""
    current = datetime.now(UTC)
    return current.replace(microsecond=current.microsecond // 1000 * 1000)


class Status(StrEnum):
    PROPOSED = "proposed"
    ACTIVE = "active"
    DISPUTED = "disputed"
    SUPERSEDED = "superseded"
    ARCHIVED = "archived"
    DELETED = "deleted"


class Provenance(StrEnum):
    USER_CONFIRMED = "user_confirmed"
    USER_STATED = "user_stated"
    FROM_SOURCE = "from_source"
    AGENT_OBSERVED = "agent_observed"
    MODEL_INFERRED = "model_inferred"
    HYPOTHESIS = "hypothesis"


class Sensitivity(StrEnum):
    PUBLIC = "public"
    NORMAL = "normal"
    SENSITIVE = "sensitive"
    RESTRICTED = "restricted"


class FactKind(StrEnum):
    ATTRIBUTE = "attribute"
    PREFERENCE = "preference"
    DECISION = "decision"
    RULE = "rule"
    EXPERIENCE = "experience"
    STATE = "state"
    NOTE = "note"


class SourceKind(StrEnum):
    USER_STATEMENT = "user_statement"
    CONVERSATION = "conversation"
    FILE = "file"
    URL = "url"
    REPOSITORY = "repository"
    AGENT_SESSION = "agent_session"
    IMPORT = "import"


class ChangeType(StrEnum):
    CREATE = "create"
    UPDATE = "update"
    CORRECT = "correct"
    SUPERSEDE = "supersede"
    ARCHIVE = "archive"
    RESTORE = "restore"
    DELETE = "delete"


class ObjectType(StrEnum):
    ENTITY = "entity"
    FACT = "fact"
    RELATION = "relation"
    SOURCE = "source"


class ProposalKind(StrEnum):
    NEW_FACT = "new_fact"
    SUPERSEDE_FACT = "supersede_fact"
    CORRECT_FACT = "correct_fact"
    ARCHIVE_FACT = "archive_fact"
    NEW_RELATION = "new_relation"


class ProposalStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    DUPLICATE = "duplicate"


class IntegrationMode(StrEnum):
    """Tryb zapisu integracji (BRIEF §10.3)."""

    READ = "read"  # tylko odczyt
    PROPOSE = "propose"  # zapis jako propozycje do akceptacji
    WRITE = "write"  # ograniczony zapis: bezpieczne propozycje akceptowane automatycznie


class ConflictStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class Entity(_Model):
    """Rzecz, o której coś wiemy: projekt, zasób, osoba, narzędzie..."""

    id: str
    type: str
    name: str = Field(min_length=1)
    aliases: list[str] = Field(default_factory=list)
    summary: str | None = None
    scope: Scope = "global"
    sensitivity: Sensitivity = Sensitivity.NORMAL
    status: Status = Status.ACTIVE
    attributes: dict[str, Any] = Field(default_factory=dict)
    created_by: str = "user"
    created_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)
    version: int = 1


class Fact(_Model):
    """Atomowa, samodzielnie zrozumiała informacja o encji."""

    id: str
    kind: FactKind = FactKind.NOTE
    content: str
    subject_id: str
    about_ids: list[str] = Field(default_factory=list)
    scope: Scope = "global"
    sensitivity: Sensitivity = Sensitivity.NORMAL
    status: Status = Status.ACTIVE
    provenance: Provenance = Provenance.USER_STATED
    source_id: str | None = None
    created_by: str = "user"
    valid_from: datetime | None = None
    valid_to: datetime | None = None
    supersedes_id: str | None = None
    created_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)
    version: int = 1
    # Klucz atrybutu „kategoria.atrybut” (np. body.height): ta sama cecha, inna wartość = zmiana.
    key: str | None = None


class Relation(_Model):
    """Skierowane, nazwane powiązanie dwóch encji."""

    id: str
    source_id: str
    target_id: str
    type: str
    scope: Scope = "global"
    status: Status = Status.ACTIVE
    provenance: Provenance = Provenance.USER_STATED
    source_ref_id: str | None = None
    valid_from: datetime | None = None
    valid_to: datetime | None = None
    created_by: str = "user"
    created_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)
    version: int = 1


class Source(_Model):
    """Pochodzenie wiedzy."""

    id: str
    kind: SourceKind
    uri: str | None = None
    title: str | None = None
    excerpt: str | None = None
    content_hash: str | None = None
    captured_at: datetime = Field(default_factory=now)
    captured_by: str = "user"


class Revision(_Model):
    """Niezmienny zapis jednej zmiany obiektu."""

    id: str
    object_id: str
    object_type: ObjectType
    version: int
    change: ChangeType
    snapshot: dict[str, Any] | None
    actor: str
    reason: str | None = None
    at: datetime = Field(default_factory=now)


Versioned = Entity | Fact | Relation


class Proposal(_Model):
    """Zmiana zgłoszona przez agenta, czekająca na decyzję użytkownika (etap 3).

    ``payload`` zawiera argumenty operacji (np. treść, encję, rodzaj faktu),
    ``checks`` wynik automatycznych kontroli: duplikaty i możliwe konflikty.
    """

    id: str
    kind: ProposalKind
    status: ProposalStatus = ProposalStatus.PENDING
    payload: dict[str, Any]
    target_id: str | None = None
    reason: str | None = None
    source_id: str | None = None
    scope: Scope = "global"
    checks: dict[str, Any] = Field(default_factory=dict)
    created_by: str
    created_at: datetime = Field(default_factory=now)
    decided_by: str | None = None
    decided_at: datetime | None = None
    decision_note: str | None = None
    result_id: str | None = None


class Conflict(_Model):
    """Zgłoszona sprzeczność między faktami, do rozstrzygnięcia przez użytkownika."""

    id: str
    fact_ids: list[str] = Field(min_length=1)
    reason: str
    status: ConflictStatus = ConflictStatus.OPEN
    created_by: str
    created_at: datetime = Field(default_factory=now)
    resolved_by: str | None = None
    resolved_at: datetime | None = None
    resolution: str | None = None
    kept_id: str | None = None


class Integration(_Model):
    """Klient z własnym tokenem, trybem zapisu i dozwolonymi zakresami (etap 5)."""

    id: str
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,39}$")
    mode: IntegrationMode = IntegrationMode.PROPOSE
    scopes: list[str] | None = None
    auto_kinds: list[FactKind] = Field(default_factory=list)
    token_hash: str
    token_hint: str
    created_at: datetime = Field(default_factory=now)
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None


class AuditEntry(_Model):
    """Ślad operacji bez treści: kto, co, na jakich obiektach, z jakim wynikiem."""

    id: str
    at: datetime = Field(default_factory=now)
    actor: str
    channel: str  # mcp-stdio, mcp-http, cli
    operation: str
    object_ids: list[str] = Field(default_factory=list)
    scopes: list[str] | None = None
    ok: bool = True
    detail: str | None = None
