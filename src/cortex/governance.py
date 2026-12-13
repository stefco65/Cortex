"""Zapis przez propozycje, deduplikacja i konflikty (etap 3, ARCHITECTURE.md §4.2).

Agenci nie zmieniają pamięci bezpośrednio. Każde zgłoszenie staje się propozycją
(:class:`~cortex.models.Proposal`) z wynikiem automatycznych kontroli:

* **sekrety**: treść wyglądająca na hasło lub klucz jest odrzucana od razu;
* **duplikaty**: identyczna treść (po normalizacji) nie tworzy propozycji, bardzo podobna
  jest oznaczana jako możliwy duplikat;
* **konflikty**: podobne, ale różne fakty tego samego rodzaju o tej samej encji
  (np. „używa MySQL” i „używa PostgreSQL”) są wskazywane jako kandydaci do zastąpienia.

Decyzję podejmuje użytkownik w CLI (``cortex review``), a zaakceptowana propozycja
wykonuje zwykłą operację :class:`~cortex.service.MemoryService`, z pełną historią.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import TYPE_CHECKING, Any

from cortex.context import query_terms
from cortex.ids import new_id
from cortex.models import (
    Conflict,
    ConflictStatus,
    Entity,
    Fact,
    FactKind,
    IntegrationMode,
    ObjectType,
    Proposal,
    ProposalKind,
    ProposalStatus,
    Provenance,
    Sensitivity,
    SourceKind,
    Status,
    now,
)
from cortex.reader import AccessError, MemoryReader
from cortex.semantic import SemanticIndex
from cortex.service import CortexError, MemoryService, NotFoundError

if TYPE_CHECKING:
    from cortex.security import Principal

log = logging.getLogger("cortex.governance")

SIM_DUPLICATE = 0.88
SIM_CONFLICT = 0.45
CONFLICT_KINDS = frozenset(
    {FactKind.ATTRIBUTE, FactKind.STATE, FactKind.DECISION, FactKind.PREFERENCE, FactKind.RULE}
)
AGENT_PROVENANCE = frozenset(
    {
        Provenance.USER_STATED,
        Provenance.FROM_SOURCE,
        Provenance.AGENT_OBSERVED,
        Provenance.MODEL_INFERRED,
        Provenance.HYPOTHESIS,
    }
)
AUTO_PROVENANCE = frozenset(
    {Provenance.USER_STATED, Provenance.FROM_SOURCE, Provenance.AGENT_OBSERVED}
)
MAX_CONTENT = 1000

_WORD = re.compile(r"\w+", re.UNICODE)
_SECRET_PATTERNS = (
    re.compile(
        r"(?i)\b(password|passwd|hasło|haslo|token|api[_ -]?key|secret|sekret)\b\s*[:=]\s*\S{4,}"
    ),
    re.compile(r"\b(sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://[^\s/:@]+:[^\s/@]+@"),  # hasło w URL
)


# ---------------------------------------------------------------------- tekst


def normalize(text: str) -> str:
    """Małe litery, bez ogonków i interpunkcji, pojedyncze spacje."""
    text = text.lower().replace("ł", "l")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(_WORD.findall(text))


def _stems(norm: str) -> set[str]:
    return {w[:6] for w in norm.split() if len(w) > 2 or w.isdigit()}


def _numbers(norm: str) -> set[str]:
    return {w for w in norm.split() if any(c.isdigit() for c in w)}


def similarity(a: str, b: str) -> float:
    """Podobieństwo 0..1: średnia z Jaccarda na rdzeniach słów i podobieństwa sekwencji."""
    na, nb = normalize(a), normalize(b)
    if na == nb:
        return 1.0
    sa, sb = _stems(na), _stems(nb)
    jaccard = len(sa & sb) / len(sa | sb) if sa | sb else 0.0
    ratio = SequenceMatcher(None, na, nb).ratio()
    return round(0.5 * jaccard + 0.5 * ratio, 3)


def detect_secret(text: str) -> bool:
    return any(p.search(text) for p in _SECRET_PATTERNS)


def redact_secrets(text: str, marker: str = "[SEKRET]") -> tuple[str, int]:
    """Zastępuje wszystko, co wygląda na sekret, znacznikiem. Zwraca tekst i liczbę zamian."""
    count = 0
    for pattern in _SECRET_PATTERNS:
        text, n = pattern.subn(marker, text)
        count += n
    return text, count


_KEY_PART = re.compile(r"[^a-z0-9_]+")


def normalize_key(key: str | None) -> str | None:
    """Klucz atrybutu w postaci ``kategoria.atrybut`` (małe litery ASCII, podkreślenia)."""
    if not key:
        return None
    parts = []
    for part in key.split(".")[:2]:
        clean = _KEY_PART.sub("_", normalize(part).replace(" ", "_")).strip("_")
        if clean:
            parts.append(clean[:40])
    return ".".join(parts) or None


def same_value(value: str, content: str) -> bool:
    """Czy treść faktu wyraża tę samą wartość (liczby albo rdzenie słów wartości)."""
    nv, nc = normalize(value), normalize(content)
    if not nv:
        return False
    numbers = _numbers(nv)
    if numbers:
        return numbers <= _numbers(nc)
    return _stems(nv) <= _stems(nc)


# ---------------------------------------------------------------------- wyniki


@dataclass
class Match:
    fact_id: str
    content: str
    similarity: float
    semantic: float | None = None  # podobieństwo znaczeniowe, gdy działa dodatek semantyczny


@dataclass
class FactChecks:
    exact_duplicate: Match | None = None
    duplicates: list[Match] = field(default_factory=list)
    conflicts: list[Match] = field(default_factory=list)
    # Podobne znaczeniowo, ale bez pewności, czy to parafraza, czy zaprzeczenie: do sprawdzenia.
    similar: list[Match] = field(default_factory=list)
    # Ten sam klucz atrybutu (np. body.height), inna wartość: zmiana do zastąpienia.
    changes: list[Match] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "duplicates": [m.__dict__ for m in self.duplicates],
            "conflicts": [m.__dict__ for m in self.conflicts],
        }
        if self.similar:
            data["similar"] = [m.__dict__ for m in self.similar]
        if self.changes:
            data["changes"] = [m.__dict__ for m in self.changes]
        return data


@dataclass
class ProposalResult:
    """Co się stało ze zgłoszeniem agenta."""

    status: str  # proposed | duplicate | already_proposed
    message: str
    proposal_id: str | None = None
    duplicate_of: str | None = None
    duplicates: list[dict[str, Any]] = field(default_factory=list)
    possible_conflicts: list[dict[str, Any]] = field(default_factory=list)
    result_id: str | None = None
    similar: list[dict[str, Any]] = field(default_factory=list)


# ---------------------------------------------------------------------- usługa


class GovernanceService:
    """Propozycje agentów i ich obsługa przez użytkownika.

    ``reader`` ogranicza, do jakich zakresów agent może pisać (te same zasady co odczyt).
    """

    def __init__(self, svc: MemoryService, reader: MemoryReader | None = None) -> None:
        self.svc = svc
        self.store = svc.store
        self.reader = reader or MemoryReader(svc.store)
        self._semantic: SemanticIndex | None = None
        self._semantic_checked = False

    @property
    def semantic(self) -> SemanticIndex | None:
        """Indeks semantyczny, jeśli użytkownik go zbudował (``cortex semantic index``)."""
        if not self._semantic_checked:
            self._semantic = SemanticIndex.open(self.store, self.svc.config)
            self._semantic_checked = True
        return self._semantic

    def _semantic_scores(self, content: str) -> dict[str, float]:
        index = self.semantic
        if index is None:
            return {}
        try:
            return {m.fact_id: m.score for m in index.nearest(content)}
        except Exception as exc:  # zapis nie może zależeć od modelu
            log.warning("Deduplikacja semantyczna pominięta: %s", exc)
            return {}

    @property
    def actor(self) -> str:
        return self.svc.actor

    # ------------------------------------------------------------------ kontrole

    def check_fact(
        self,
        subject_id: str | None,
        content: str,
        kind: FactKind,
        ignore: Sequence[str] = (),
        key: str | None = None,
        value: str | None = None,
    ) -> FactChecks:
        """Szuka duplikatów i możliwych konfliktów wśród aktywnych faktów.

        Z kluczem atrybutu (``key``) fakt o tej samej encji i kluczu z tą samą wartością jest
        duplikatem, a z inną wartością zmianą (``changes``), niezależnie od podobieństwa słów."""
        checks = FactChecks()
        pool: dict[str, Fact] = {}
        keyed: set[str] = set()
        if subject_id and key:
            for fact in self.store.facts_by_key(subject_id, key):
                if fact.id in ignore:
                    continue
                keyed.add(fact.id)
                match = Match(fact.id, fact.content, similarity(content, fact.content))
                if normalize(fact.content) == normalize(content) or (
                    value and same_value(value, fact.content)
                ):
                    checks.exact_duplicate = match
                else:
                    checks.changes.append(match)
        if subject_id:
            for fact in self.store.list_facts(subject_id, limit=500):
                pool[fact.id] = fact
        query = query_terms(content)
        hits = self.reader.search(query, object_types=[ObjectType.FACT], limit=15) if query else []
        for hit in hits:
            found = self.store.get_fact(hit.object_id)
            if found is not None and found.status == Status.ACTIVE:
                pool.setdefault(found.id, found)
        semantic = self._semantic_scores(content)
        for fact_id in semantic:
            found = self.reader.get_fact(fact_id)
            if found is not None and found.status == Status.ACTIVE:
                pool.setdefault(found.id, found)
        settings = self.semantic.settings if self.semantic else None
        norm = normalize(content)
        for fact in pool.values():
            if fact.id in ignore or fact.id in keyed:
                continue
            sim = similarity(content, fact.content)
            sem = semantic.get(fact.id)
            match = Match(fact.id, fact.content, max(sim, sem or 0.0), sem)
            other = normalize(fact.content)
            if other == norm:
                checks.exact_duplicate = match
                continue
            same_subject = fact.subject_id == subject_id
            sem_dup = sem is not None and settings is not None and sem >= settings.duplicate
            sem_similar = sem is not None and settings is not None and sem >= settings.similar
            if (sim >= SIM_DUPLICATE or sem_dup) and _numbers(norm) == _numbers(other):
                checks.duplicates.append(match)
            elif (
                same_subject
                and sim >= SIM_CONFLICT
                and kind in CONFLICT_KINDS
                and fact.kind == kind
            ):
                checks.conflicts.append(match)
            elif sem_similar:
                # Model nie odróżnia parafrazy od zaprzeczenia: pokazujemy jako „podobne”.
                checks.similar.append(match)
        checks.duplicates.sort(key=lambda m: -m.similarity)
        checks.conflicts.sort(key=lambda m: -m.similarity)
        checks.similar.sort(key=lambda m: -m.similarity)
        return checks

    def _pending_same(self, kind: ProposalKind, key: dict[str, Any]) -> Proposal | None:
        for proposal in self.store.list_proposals([ProposalStatus.PENDING], limit=1000):
            if proposal.kind != kind:
                continue
            if all(self._same_value(proposal.payload.get(k), v, k) for k, v in key.items()):
                return proposal
        return None

    @staticmethod
    def _same_value(current: Any, wanted: Any, key: str) -> bool:
        if key == "content" and current is not None and wanted is not None:
            return normalize(str(current)) == normalize(str(wanted))
        return bool(current == wanted)

    def _check_scope(self, scope: str) -> None:
        if not self.reader.access.allows_scope(scope):
            raise AccessError(f"Zapis w zakresie {scope!r} jest niedostępny dla tego połączenia.")

    def _check_content(self, content: str) -> str:
        content = " ".join(content.split())
        if not content:
            raise CortexError("Treść nie może być pusta.")
        if len(content) > MAX_CONTENT:
            raise CortexError(
                f"Treść ma {len(content)} znaków (limit {MAX_CONTENT}). "
                "Fakt powinien być jednym, samodzielnym zdaniem; podziel go na kilka."
            )
        if detect_secret(content):
            raise CortexError(
                "Treść wygląda na sekret (hasło, token, klucz). Cortex nie przechowuje sekretów; "
                "zapisz tylko referencję, np. 'secret_ref: vault://…'."
            )
        return content

    @staticmethod
    def _check_provenance(provenance: Provenance) -> Provenance:
        if provenance not in AGENT_PROVENANCE:
            raise CortexError(
                "Agent nie może oznaczyć faktu jako potwierdzonego przez użytkownika. "
                f"Dozwolone: {', '.join(sorted(AGENT_PROVENANCE))}."
            )
        return provenance

    def _source_payload(self, source: dict[str, Any] | None) -> dict[str, Any] | None:
        if not source:
            return None
        allowed = {"kind", "title", "uri", "excerpt"}
        data = {k: v for k, v in source.items() if k in allowed and v}
        data["kind"] = SourceKind(data.get("kind", SourceKind.AGENT_SESSION)).value
        for value in data.values():
            if isinstance(value, str) and detect_secret(value):
                raise CortexError("Źródło zawiera coś, co wygląda na sekret.")
        return data

    def _save(self, proposal: Proposal) -> Proposal:
        with self.store.transaction():
            self.store.put_proposal(proposal)
        return proposal

    # ------------------------------------------------------------------ zgłoszenia agentów

    def propose_fact(
        self,
        subject: str,
        content: str,
        kind: FactKind = FactKind.NOTE,
        about: Sequence[str] = (),
        scope: str | None = None,
        provenance: Provenance = Provenance.AGENT_OBSERVED,
        source: dict[str, Any] | None = None,
        reason: str | None = None,
        new_subject_type: str | None = None,
        new_subject_summary: str | None = None,
        key: str | None = None,
        value: str | None = None,
        sensitivity: Sensitivity | None = None,
        meta: dict[str, Any] | None = None,
    ) -> ProposalResult:
        content = self._check_content(content)
        provenance = self._check_provenance(provenance)
        key = normalize_key(key)
        payload: dict[str, Any] = {
            "content": content,
            "kind": kind.value,
            "provenance": provenance.value,
        }
        if key:
            payload["key"] = key
        if meta:
            payload["meta"] = meta
        entity: Entity | None
        try:
            entity = self.reader.resolve_entity(subject)
        except NotFoundError:
            if not new_subject_type:
                hits = self.reader.search(subject, limit=5)
                hint = ", ".join(f"{h.title or h.snippet} ({h.object_id})" for h in hits) or "brak"
                raise NotFoundError(
                    f"Nie znaleziono encji {subject!r}. Podobne: {hint}. Podaj istniejącą encję "
                    "albo new_subject_type, żeby zaproponować nową."
                ) from None
            entity = None
            self.svc.config.check_entity_type(new_subject_type)
            payload["new_subject"] = {
                "type": new_subject_type,
                "name": subject.strip(),
                "summary": new_subject_summary,
            }
        payload["subject_id"] = entity.id if entity else None
        about_ids = [self.reader.resolve_entity(a).id for a in about]
        if about_ids:
            payload["about_ids"] = about_ids
        target_scope = scope or (entity.scope if entity else "global")
        self._check_scope(target_scope)
        if entity and entity.sensitivity == Sensitivity.RESTRICTED:
            payload["sensitivity"] = entity.sensitivity.value
        elif sensitivity is not None and sensitivity != Sensitivity.NORMAL:
            payload["sensitivity"] = sensitivity.value

        checks = self.check_fact(entity.id if entity else None, content, kind, key=key, value=value)
        if checks.exact_duplicate:
            dup = checks.exact_duplicate
            return ProposalResult(
                "duplicate",
                f"Ten fakt już jest w pamięci ({dup.fact_id}); nic nie zapisano.",
                duplicate_of=dup.fact_id,
            )
        same = {"subject_id": payload["subject_id"], "content": content}
        if entity is None:
            same["new_subject"] = payload["new_subject"]
        existing = self._pending_same(ProposalKind.NEW_FACT, same)
        if existing:
            return ProposalResult(
                "already_proposed",
                f"Taka propozycja już czeka na akceptację ({existing.id}).",
                proposal_id=existing.id,
            )
        proposal = self._save(
            Proposal(
                id=new_id("proposal"),
                kind=ProposalKind.NEW_FACT,
                payload={**payload, "source": self._source_payload(source)},
                reason=reason,
                scope=target_scope,
                checks=checks.as_dict(),
                created_by=self.actor,
            )
        )
        return self._result(proposal, checks)

    def propose_change(
        self,
        fact_id: str,
        change: ProposalKind | str,
        content: str | None = None,
        reason: str | None = None,
        source: dict[str, Any] | None = None,
    ) -> ProposalResult:
        kind = ProposalKind(change)
        if kind not in (
            ProposalKind.SUPERSEDE_FACT,
            ProposalKind.CORRECT_FACT,
            ProposalKind.ARCHIVE_FACT,
        ):
            raise CortexError(
                "Zmiana musi być jedną z: supersede_fact, correct_fact, archive_fact."
            )
        fact = self.reader.get_fact(fact_id)
        if fact is None or fact.status not in (Status.ACTIVE, Status.DISPUTED):
            raise NotFoundError(f"Nie znaleziono aktywnego faktu {fact_id!r}.")
        if not reason or not reason.strip():
            raise CortexError("Podaj powód zmiany (reason).")
        payload: dict[str, Any] = {"source": self._source_payload(source)}
        checks = FactChecks()
        if kind != ProposalKind.ARCHIVE_FACT:
            if not content:
                raise CortexError("Zastąpienie i korekta wymagają nowej treści (content).")
            payload["content"] = self._check_content(content)
            if normalize(payload["content"]) == normalize(fact.content):
                return ProposalResult(
                    "duplicate", "Nowa treść jest taka sama jak obecna.", duplicate_of=fact.id
                )
            checks = self.check_fact(
                fact.subject_id, payload["content"], fact.kind, [fact.id], key=fact.key
            )
            if checks.exact_duplicate:
                dup = checks.exact_duplicate
                return ProposalResult(
                    "duplicate",
                    f"Taki fakt już istnieje ({dup.fact_id}). Rozważ archive_fact dla {fact.id}.",
                    duplicate_of=dup.fact_id,
                )
        existing = self._pending_same(kind, {"fact_id": fact.id, "content": payload.get("content")})
        if existing:
            return ProposalResult(
                "already_proposed",
                f"Taka propozycja już czeka na akceptację ({existing.id}).",
                proposal_id=existing.id,
            )
        payload["fact_id"] = fact.id
        payload["previous_content"] = fact.content
        proposal = self._save(
            Proposal(
                id=new_id("proposal"),
                kind=kind,
                payload=payload,
                target_id=fact.id,
                reason=reason.strip(),
                scope=fact.scope,
                checks=checks.as_dict(),
                created_by=self.actor,
            )
        )
        return self._result(proposal, checks)

    def propose_relation(
        self,
        source: str,
        relation_type: str,
        target: str,
        reason: str | None = None,
    ) -> ProposalResult:
        src = self.reader.resolve_entity(source)
        dst = self.reader.resolve_entity(target)
        if src.id == dst.id:
            raise CortexError("Relacja musi łączyć dwie różne encje.")
        self.svc.config.check_relation_type(relation_type)
        for rel in self.store.list_relations(src.id):
            if (rel.source_id, rel.target_id, rel.type) == (src.id, dst.id, relation_type):
                return ProposalResult(
                    "duplicate", f"Taka relacja już istnieje ({rel.id}).", duplicate_of=rel.id
                )
        key = {"source_id": src.id, "type": relation_type, "target_id": dst.id}
        existing = self._pending_same(ProposalKind.NEW_RELATION, key)
        if existing:
            return ProposalResult(
                "already_proposed",
                f"Taka propozycja już czeka na akceptację ({existing.id}).",
                proposal_id=existing.id,
            )
        scope = dst.scope if src.scope == "global" else src.scope
        self._check_scope(scope)
        proposal = self._save(
            Proposal(
                id=new_id("proposal"),
                kind=ProposalKind.NEW_RELATION,
                payload={**key, "source_name": src.name, "target_name": dst.name},
                reason=reason,
                scope=scope,
                created_by=self.actor,
            )
        )
        return self._result(proposal, FactChecks())

    @staticmethod
    def _result(proposal: Proposal, checks: FactChecks) -> ProposalResult:
        message = f"Zapisano propozycję {proposal.id}; czeka na akceptację użytkownika."
        if checks.conflicts:
            ids = ", ".join(m.fact_id for m in checks.conflicts[:3])
            message += (
                f" Możliwa sprzeczność z {ids}: jeśli to zmiana stanu, lepiej użyć update_fact "
                "(supersede)."
            )
        return ProposalResult(
            "proposed",
            message,
            proposal_id=proposal.id,
            duplicates=[m.__dict__ for m in checks.duplicates],
            possible_conflicts=[m.__dict__ for m in checks.conflicts],
            similar=[m.__dict__ for m in checks.similar],
        )

    def report_conflict(self, fact_ids: Sequence[str], reason: str) -> Conflict:
        ids = list(dict.fromkeys(fact_ids))
        if not ids:
            raise CortexError("Podaj co najmniej jeden fakt.")
        if not reason.strip():
            raise CortexError("Opisz, na czym polega sprzeczność (reason).")
        for fact_id in ids:
            if self.reader.get_fact(fact_id) is None:
                raise NotFoundError(f"Nie znaleziono faktu {fact_id!r}.")
        for conflict in self.store.list_conflicts([ConflictStatus.OPEN], ids[0]):
            if set(conflict.fact_ids) == set(ids):
                return conflict
        conflict = Conflict(
            id=new_id("conflict"), fact_ids=ids, reason=reason.strip(), created_by=self.actor
        )
        with self.store.transaction():
            self.store.put_conflict(conflict)
        return conflict

    # ------------------------------------------------------------------ ograniczony zapis

    def auto_accept(self, result: ProposalResult, principal: Principal) -> ProposalResult:
        """W trybie ``write`` akceptuje bezpieczne propozycje bez udziału człowieka.

        Bezpieczna = nowy fakt o istniejącej encji, rodzaju z ``principal.auto_kinds``,
        z pochodzeniem innym niż wniosek modelu, bez możliwych duplikatów i sprzeczności;
        albo nowa relacja. Zmiany istniejących faktów zawsze czekają na człowieka.
        """
        if principal.mode != IntegrationMode.WRITE or result.status != "proposed":
            return result
        assert result.proposal_id is not None
        proposal = self.get_proposal(result.proposal_id)
        p = proposal.payload
        if proposal.kind == ProposalKind.NEW_FACT:
            safe = (
                p.get("subject_id") is not None
                and FactKind(p["kind"]) in principal.auto_kinds
                and Provenance(p["provenance"]) in AUTO_PROVENANCE
                and not proposal.checks.get("duplicates")
                and not proposal.checks.get("conflicts")
                and not proposal.checks.get("changes")
            )
        else:
            safe = proposal.kind == ProposalKind.NEW_RELATION
        if not safe:
            result.message += " (Wymaga akceptacji użytkownika mimo trybu write.)"
            return result
        result.result_id = self.accept(proposal.id, note="automatycznie (tryb write)")
        result.status = "accepted"
        result.message = f"Zapisano automatycznie jako {result.result_id} (tryb write)."
        return result

    # ------------------------------------------------------------------ decyzje użytkownika

    def get_proposal(self, proposal_id: str) -> Proposal:
        proposal = self.store.get_proposal(proposal_id)
        if proposal is None:
            raise NotFoundError(f"Nie znaleziono propozycji {proposal_id!r}.")
        return proposal

    def pending(self, limit: int = 100) -> list[Proposal]:
        return self.store.list_proposals([ProposalStatus.PENDING], limit)

    def _pending(self, proposal_id: str) -> Proposal:
        proposal = self.get_proposal(proposal_id)
        if proposal.status != ProposalStatus.PENDING:
            raise CortexError(f"Propozycja {proposal_id} ma już status {proposal.status}.")
        return proposal

    def _decide(
        self,
        proposal: Proposal,
        status: ProposalStatus,
        note: str | None,
        result_id: str | None = None,
    ) -> None:
        proposal.status = status
        proposal.decided_by = self.actor
        proposal.decided_at = now()
        proposal.decision_note = note
        proposal.result_id = result_id
        self.store.put_proposal(proposal)

    def accept(
        self,
        proposal_id: str,
        content: str | None = None,
        supersede: str | None = None,
        note: str | None = None,
    ) -> str:
        """Wykonuje propozycję. ``content`` poprawia treść, ``supersede`` zamienia nowy fakt
        w zastąpienie wskazanego. Zwraca id utworzonego lub zmienionego obiektu."""
        proposal = self._pending(proposal_id)
        p = proposal.payload
        agent = MemoryService(self.store, self.svc.config, actor=proposal.created_by)
        why = f"akceptacja {proposal.id} ({self.actor})" + (f": {note}" if note else "")
        why = f"{proposal.reason}; {why}" if proposal.reason else why
        text = " ".join(content.split()) if content else p.get("content")
        with self.store.transaction():
            source_id = None
            if p.get("source"):
                src = p["source"]
                source_id = agent.add_source(
                    SourceKind(src["kind"]), src.get("uri"), src.get("title"), src.get("excerpt")
                ).id
            result_id: str
            if proposal.kind == ProposalKind.NEW_FACT and supersede:
                result_id = agent.supersede_fact(
                    supersede,
                    str(text),
                    reason=why,
                    source_id=source_id,
                    provenance=Provenance(p["provenance"]),
                ).id
            elif proposal.kind == ProposalKind.NEW_FACT:
                subject_id = p.get("subject_id")
                if subject_id is None:
                    new = p["new_subject"]
                    subject_id = agent.add_entity(
                        new["type"],
                        new["name"],
                        summary=new.get("summary"),
                        scope=proposal.scope,
                        reason=why,
                    ).id
                fact = agent.add_fact(
                    subject_id,
                    str(text),
                    kind=FactKind(p["kind"]),
                    about=p.get("about_ids", []),
                    scope=proposal.scope,
                    sensitivity=Sensitivity(p["sensitivity"]) if p.get("sensitivity") else None,
                    provenance=Provenance(p["provenance"]),
                    source_id=source_id,
                    reason=why,
                    key=p.get("key"),
                )
                result_id = fact.id
            elif proposal.kind == ProposalKind.SUPERSEDE_FACT:
                result_id = agent.supersede_fact(
                    p["fact_id"], str(text), reason=why, source_id=source_id
                ).id
            elif proposal.kind == ProposalKind.CORRECT_FACT:
                result_id = agent.correct_fact(
                    p["fact_id"], str(text), reason=why, source_id=source_id
                ).id
            elif proposal.kind == ProposalKind.ARCHIVE_FACT:
                result_id = agent.archive(p["fact_id"], reason=why).id
            else:
                result_id = agent.relate(p["source_id"], p["type"], p["target_id"], reason=why).id
            self._decide(proposal, ProposalStatus.ACCEPTED, note, result_id)
        return result_id

    def reject(
        self, proposal_id: str, note: str | None = None, duplicate_of: str | None = None
    ) -> Proposal:
        proposal = self._pending(proposal_id)
        status = ProposalStatus.DUPLICATE if duplicate_of else ProposalStatus.REJECTED
        if duplicate_of and self.store.get_fact(duplicate_of) is None:
            raise NotFoundError(f"Nie znaleziono faktu {duplicate_of!r}.")
        with self.store.transaction():
            self._decide(proposal, status, note, duplicate_of)
        return proposal

    # ------------------------------------------------------------------ konflikty

    def get_conflict(self, conflict_id: str) -> Conflict:
        conflict = self.store.get_conflict(conflict_id)
        if conflict is None:
            raise NotFoundError(f"Nie znaleziono konfliktu {conflict_id!r}.")
        return conflict

    def open_conflicts(self) -> list[Conflict]:
        return self.store.list_conflicts([ConflictStatus.OPEN])

    def mark_disputed(self, conflict_id: str) -> Conflict:
        """Oznacza fakty konfliktu jako sporne (widoczne w kontekście z ostrzeżeniem)."""
        conflict = self.get_conflict(conflict_id)
        if conflict.status != ConflictStatus.OPEN:
            raise CortexError(f"Konflikt {conflict_id} ma status {conflict.status}.")
        with self.store.transaction():
            for fact_id in conflict.fact_ids:
                fact = self.store.get_fact(fact_id)
                if fact is not None and fact.status == Status.ACTIVE:
                    self.svc.update_fact(
                        fact_id, reason=f"konflikt {conflict.id}", status=Status.DISPUTED
                    )
        return conflict

    def resolve_conflict(
        self,
        conflict_id: str,
        keep: str | None = None,
        note: str | None = None,
    ) -> Conflict:
        """Rozstrzyga konflikt. ``keep`` zostaje aktywny, pozostałe fakty są archiwizowane.
        Bez ``keep`` konflikt jest odrzucany (fakty bez zmian, sporne wracają do aktywnych)."""
        conflict = self.get_conflict(conflict_id)
        if conflict.status != ConflictStatus.OPEN:
            raise CortexError(f"Konflikt {conflict_id} ma status {conflict.status}.")
        if keep and keep not in conflict.fact_ids:
            raise CortexError(f"{keep} nie należy do konfliktu {conflict_id}.")
        reason = f"konflikt {conflict.id}" + (f": {note}" if note else "")
        with self.store.transaction():
            for fact_id in conflict.fact_ids:
                fact = self.store.get_fact(fact_id)
                if fact is None or fact.status in (Status.DELETED, Status.SUPERSEDED):
                    continue
                if keep and fact_id != keep:
                    if fact.status != Status.ARCHIVED:
                        self.svc.archive(fact_id, reason=reason)
                elif fact.status == Status.DISPUTED:
                    self.svc.update_fact(fact_id, reason=reason, status=Status.ACTIVE)
            conflict.status = ConflictStatus.RESOLVED if keep else ConflictStatus.DISMISSED
            conflict.resolved_by = self.svc.actor
            conflict.resolved_at = now()
            conflict.resolution = note
            conflict.kept_id = keep
            self.store.put_conflict(conflict)
        return conflict
