"""Integracje z tokenami, tryby zapisu i audyt (etap 5, ARCHITECTURE.md §7).

Każdy klient (Claude Desktop, Codex na laptopie, Gemini na serwerze...) dostaje własną
integrację: nazwę, tryb zapisu, listę zakresów i token. Token jest pokazywany raz, w bazie
zostaje tylko jego skrót SHA-256. Ten sam :class:`Principal` opisuje połączenie lokalne
(stdio, bez tokenu) i zdalne (HTTP z tokenem), więc adaptery nie rozróżniają tych przypadków.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from collections.abc import Sequence
from dataclasses import dataclass, field

from cortex.ids import new_id
from cortex.models import AuditEntry, FactKind, Integration, IntegrationMode, now
from cortex.reader import ScopeAccess
from cortex.service import CortexError, NotFoundError
from cortex.store.base import MemoryStore

TOKEN_PREFIX = "ctx_"
_TOKEN = re.compile(r"^ctx_[A-Za-z0-9_-]{32,}$")

DEFAULT_AUTO_KINDS = (
    FactKind.EXPERIENCE,
    FactKind.STATE,
    FactKind.ATTRIBUTE,
    FactKind.NOTE,
)
"""Rodzaje faktów akceptowane automatycznie w trybie ``write``. Preferencje, zasady
i decyzje zawsze czekają na człowieka, bo najmocniej sterują zachowaniem agentów."""


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


@dataclass(frozen=True)
class Principal:
    """Kto łączy się z pamięcią i co mu wolno."""

    name: str
    mode: IntegrationMode = IntegrationMode.PROPOSE
    scopes: tuple[str, ...] | None = None
    auto_kinds: tuple[FactKind, ...] = field(default=DEFAULT_AUTO_KINDS)
    channel: str = "mcp-stdio"

    @property
    def actor(self) -> str:
        return f"agent:{self.name}"

    @property
    def access(self) -> ScopeAccess:
        return ScopeAccess.of(self.scopes)

    @property
    def can_write(self) -> bool:
        return self.mode != IntegrationMode.READ

    @classmethod
    def of(cls, integration: Integration, channel: str) -> Principal:
        return cls(
            name=integration.name,
            mode=integration.mode,
            scopes=tuple(integration.scopes) if integration.scopes else None,
            auto_kinds=tuple(integration.auto_kinds),
            channel=channel,
        )

    def restrict(self, scopes: Sequence[str] | None = None, read_only: bool = False) -> Principal:
        """Dalsze zawężenie (np. flagami CLI); nigdy nie rozszerza uprawnień."""
        narrowed = self.access.narrow(scopes) if scopes else self.access
        mode = IntegrationMode.READ if read_only else self.mode
        return Principal(
            self.name,
            mode,
            narrowed.patterns,
            self.auto_kinds,
            self.channel,
        )


class IntegrationService:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    def get(self, name: str) -> Integration:
        integration = self.store.get_integration(name)
        if integration is None:
            raise NotFoundError(f"Nie ma integracji {name!r}. Utwórz ją: cortex integration add.")
        return integration

    def add(
        self,
        name: str,
        mode: IntegrationMode = IntegrationMode.PROPOSE,
        scopes: Sequence[str] | None = None,
        auto_kinds: Sequence[FactKind] | None = None,
    ) -> tuple[Integration, str]:
        """Tworzy integrację i zwraca ją razem z tokenem (pokazywanym tylko raz)."""
        if self.store.get_integration(name) is not None:
            raise CortexError(f"Integracja {name!r} już istnieje.")
        ScopeAccess.of(scopes)  # walidacja wzorców
        for scope in scopes or ():
            _check_scope_pattern(scope)
        token = new_token()
        integration = Integration(
            id=new_id("integration"),
            name=name,
            mode=mode,
            scopes=list(scopes) if scopes else None,
            auto_kinds=list(auto_kinds if auto_kinds is not None else DEFAULT_AUTO_KINDS),
            token_hash=hash_token(token),
            token_hint=token[:8] + "…",
        )
        with self.store.transaction():
            self.store.put_integration(integration)
        return integration, token

    def update(
        self,
        name: str,
        mode: IntegrationMode | None = None,
        scopes: Sequence[str] | None = None,
        auto_kinds: Sequence[FactKind] | None = None,
    ) -> Integration:
        integration = self.get(name)
        if mode is not None:
            integration.mode = mode
        if scopes is not None:
            for scope in scopes:
                _check_scope_pattern(scope)
            integration.scopes = list(scopes) or None
        if auto_kinds is not None:
            integration.auto_kinds = list(auto_kinds)
        with self.store.transaction():
            self.store.put_integration(integration)
        return integration

    def rotate(self, name: str) -> tuple[Integration, str]:
        integration = self.get(name)
        token = new_token()
        integration.token_hash = hash_token(token)
        integration.token_hint = token[:8] + "…"
        integration.revoked_at = None
        with self.store.transaction():
            self.store.put_integration(integration)
        return integration, token

    def revoke(self, name: str) -> Integration:
        integration = self.get(name)
        integration.revoked_at = now()
        with self.store.transaction():
            self.store.put_integration(integration)
        return integration

    def authenticate(self, token: str) -> Integration | None:
        """Integracja dla tokenu albo ``None`` (zły format, nieznany, unieważniony)."""
        if not _TOKEN.match(token or ""):
            return None
        digest = hash_token(token)
        integration = self.store.find_integration_by_token_hash(digest)
        if integration is None or integration.revoked_at is not None:
            return None
        if not hmac.compare_digest(integration.token_hash, digest):
            return None
        integration.last_used_at = now()
        self.store.put_integration(integration)
        return integration


def _check_scope_pattern(scope: str) -> None:
    from cortex.models import SCOPE_PATTERN

    if scope == "*" or SCOPE_PATTERN.match(scope) or re.match(r"^(project|org):\*$", scope):
        return
    raise CortexError(f"Nieprawidłowy zakres {scope!r}.")


def audit(
    store: MemoryStore,
    principal: Principal,
    operation: str,
    object_ids: Sequence[str] = (),
    ok: bool = True,
    detail: str | None = None,
) -> None:
    """Zapisuje ślad operacji. Bez treści faktów, tylko identyfikatory i krótki opis."""
    store.add_audit(
        AuditEntry(
            id=new_id("audit"),
            actor=principal.actor,
            channel=principal.channel,
            operation=operation,
            object_ids=list(dict.fromkeys(object_ids))[:50],
            scopes=list(principal.scopes) if principal.scopes else None,
            ok=ok,
            detail=(detail or None) and str(detail)[:300],
        )
    )
