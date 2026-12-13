from __future__ import annotations

import pytest

from cortex.demo import load_demo
from cortex.governance import GovernanceService, detect_secret, normalize, similarity
from cortex.models import (
    ChangeType,
    ConflictStatus,
    FactKind,
    ProposalKind,
    ProposalStatus,
    Provenance,
    Status,
)
from cortex.reader import AccessError, MemoryReader, ScopeAccess
from cortex.service import CortexError, MemoryService, NotFoundError


@pytest.fixture
def gov(svc: MemoryService) -> GovernanceService:
    load_demo(svc)
    agent = MemoryService(svc.store, svc.config, actor="agent:test")
    return GovernanceService(agent)


@pytest.fixture
def user(svc: MemoryService) -> GovernanceService:
    return GovernanceService(svc)


def test_text_helpers() -> None:
    assert normalize("Zażółć  GĘŚLĄ, jaźń!") == "zazolc gesla jazn"
    assert similarity("Sklep używa bazy MySQL.", "sklep uzywa bazy mysql") == 1.0
    assert similarity("Sklep używa bazy MySQL.", "Sklep używa bazy PostgreSQL.") > 0.45
    assert similarity("Sklep używa bazy MySQL.", "Kot lubi mleko.") < 0.3
    assert detect_secret("token: ghp_abcdefghijklmnopqrstuvwxyz123456")
    assert detect_secret("postgres://admin:s3cret@db:5432/app")
    assert not detect_secret("Hasła trzymamy w Vault (secret_ref: vault://db).")


def test_new_fact_flow(gov: GovernanceService, user: GovernanceService) -> None:
    result = gov.propose_fact(
        "Sklep Demo",
        "Sklep Demo wdrażany jest na Fly.io.",
        kind=FactKind.ATTRIBUTE,
        source={"kind": "file", "title": "fly.toml"},
        reason="z konfiguracji repo",
    )
    assert result.status == "proposed" and result.proposal_id
    assert not gov.store.search("Fly")  # propozycja nie trafia do pamięci

    fact_id = user.accept(result.proposal_id, note="ok")
    fact = gov.store.get_fact(fact_id)
    assert fact is not None and fact.status == Status.ACTIVE
    assert fact.created_by == "agent:test" and fact.provenance == Provenance.AGENT_OBSERVED
    assert fact.source_id and gov.store.get_source(fact.source_id).title == "fly.toml"  # type: ignore[union-attr]
    revision = gov.store.list_revisions(fact_id)[0]
    assert "akceptacja" in (revision.reason or "")
    proposal = gov.get_proposal(result.proposal_id)
    assert proposal.status == ProposalStatus.ACCEPTED and proposal.result_id == fact_id
    with pytest.raises(CortexError):
        user.accept(result.proposal_id)


def test_duplicates(gov: GovernanceService) -> None:
    exact = gov.propose_fact("Zadaniownik", "zadaniownik jest na etapie projektowania API")
    assert exact.status == "duplicate" and exact.duplicate_of

    first = gov.propose_fact("Zadaniownik", "Zadaniownik używa FastAPI.", kind=FactKind.ATTRIBUTE)
    second = gov.propose_fact("Zadaniownik", "Zadaniownik  używa FastAPI", kind=FactKind.ATTRIBUTE)
    assert second.status == "already_proposed" and second.proposal_id == first.proposal_id

    near = gov.propose_fact(
        "Zadaniownik", "Zadaniownik jest na etapie projektowania API REST.", kind=FactKind.STATE
    )
    assert near.status == "proposed" and near.duplicates


def test_conflict_candidate_and_supersede_on_accept(
    gov: GovernanceService, user: GovernanceService
) -> None:
    current = gov.store.search("PostgreSQL migracja")[0].object_id
    result = gov.propose_fact(
        "Sklep Demo", "Sklep Demo używa bazy MongoDB.", kind=FactKind.ATTRIBUTE
    )
    assert [c["fact_id"] for c in result.possible_conflicts] == [current]

    new_id = user.accept(result.proposal_id, supersede=current)  # type: ignore[arg-type]
    old = gov.store.get_fact(current)
    assert old is not None and old.status == Status.SUPERSEDED
    new = gov.store.get_fact(new_id)
    assert new is not None and new.supersedes_id == current


def test_change_proposals(gov: GovernanceService, user: GovernanceService) -> None:
    fact_id = gov.store.search("JSONB")[0].object_id
    with pytest.raises(CortexError):
        gov.propose_change(fact_id, ProposalKind.CORRECT_FACT, "x", reason="")
    correct = gov.propose_change(
        fact_id,
        ProposalKind.CORRECT_FACT,
        "Wybrano PostgreSQL zamiast MySQL ze względu na JSONB.",
        reason="literówka",
    )
    user.accept(correct.proposal_id)  # type: ignore[arg-type]
    revisions = gov.store.list_revisions(fact_id)
    assert revisions[-1].change == ChangeType.CORRECT

    archive = gov.propose_change(fact_id, ProposalKind.ARCHIVE_FACT, reason="nieaktualne")
    rejected = user.reject(archive.proposal_id, note="nadal aktualne")  # type: ignore[arg-type]
    assert rejected.status == ProposalStatus.REJECTED
    assert gov.store.get_fact(fact_id).status == Status.ACTIVE  # type: ignore[union-attr]


def test_new_subject_and_relation(gov: GovernanceService, user: GovernanceService) -> None:
    with pytest.raises(NotFoundError):
        gov.propose_fact("Postmark", "Postmark wysyła maile transakcyjne.")
    result = gov.propose_fact(
        "Postmark",
        "Postmark wysyła maile transakcyjne sklepu.",
        new_subject_type="tool",
        new_subject_summary="Usługa e-mail",
    )
    fact_id = user.accept(result.proposal_id)  # type: ignore[arg-type]
    entity = gov.store.get_entity(gov.store.get_fact(fact_id).subject_id)  # type: ignore[union-attr]
    assert entity is not None and entity.name == "Postmark" and entity.created_by == "agent:test"

    rel = gov.propose_relation("Sklep Demo", "uses", "Postmark", reason="z kodu")
    relation_id = user.accept(rel.proposal_id)  # type: ignore[arg-type]
    assert gov.store.get_relation(relation_id) is not None
    assert gov.propose_relation("Sklep Demo", "uses", "Postmark").status == "duplicate"


def test_agent_limits(gov: GovernanceService) -> None:
    with pytest.raises(CortexError):
        gov.propose_fact("Ja", "Lubi kawę.", provenance=Provenance.USER_CONFIRMED)
    with pytest.raises(CortexError):
        gov.propose_fact("Ja", "api_key = sk-abcdefghijklmnopqrstuv")
    with pytest.raises(CortexError):
        gov.propose_fact("Ja", "x" * 1001)
    limited = GovernanceService(gov.svc, MemoryReader(gov.store, ScopeAccess.of(["global"])))
    with pytest.raises(AccessError):
        limited.propose_fact("Ja", "Pracuje nad czymś tajnym.", scope="work")
    with pytest.raises(NotFoundError):
        limited.propose_fact("Sklep Demo", "Coś o sklepie.")  # encja spoza zakresu


def test_conflict_lifecycle(gov: GovernanceService, user: GovernanceService) -> None:
    me = gov.store.find_entities("Ja")[0]
    a = gov.svc.add_fact(me.id, "Pracuje zdalnie z Krakowa.", kind=FactKind.ATTRIBUTE)
    b = gov.svc.add_fact(me.id, "Pracuje zdalnie z Gdańska.", kind=FactKind.ATTRIBUTE)
    conflict = gov.report_conflict([a.id, b.id], "dwa różne miasta")
    assert gov.report_conflict([b.id, a.id], "to samo").id == conflict.id

    user.mark_disputed(conflict.id)
    assert gov.store.get_fact(a.id).status == Status.DISPUTED  # type: ignore[union-attr]

    resolved = user.resolve_conflict(conflict.id, keep=b.id, note="przeprowadzka")
    assert resolved.status == ConflictStatus.RESOLVED
    assert gov.store.get_fact(a.id).status == Status.ARCHIVED  # type: ignore[union-attr]
    assert gov.store.get_fact(b.id).status == Status.ACTIVE  # type: ignore[union-attr]
    assert not gov.open_conflicts()

    other = gov.report_conflict([b.id], "chyba nieaktualne")
    assert user.resolve_conflict(other.id).status == ConflictStatus.DISMISSED
