"""Fikcyjne dane demonstracyjne (zadanie 1.13). Używane w testach i do szybkiego startu."""

from __future__ import annotations

from cortex.models import FactKind, Provenance, SourceKind
from cortex.service import MemoryService


def load_demo(svc: MemoryService) -> None:
    """Wypełnia pustą bazę przykładowym profilem, dwoma projektami, zasobem i decyzją."""
    talk = svc.add_source(
        SourceKind.USER_STATEMENT, title="Rozmowa wstępna", excerpt="Ustalenia startowe"
    )

    me = svc.add_entity("person", "Ja", summary="Właściciel pamięci", aliases=["właściciel"])
    python = svc.add_entity("technology", "Python", aliases=["py"])
    postgres = svc.add_entity("technology", "PostgreSQL", aliases=["postgres", "pg"])
    shop = svc.add_entity(
        "project",
        "Sklep Demo",
        summary="Przykładowy sklep internetowy",
        scope="project:sklep-demo",
        aliases=["sklep"],
    )
    tasks = svc.add_entity(
        "project",
        "Zadaniownik",
        summary="Backend do zarządzania zadaniami",
        scope="project:zadaniownik",
    )
    db = svc.add_entity(
        "resource",
        "dev-postgres-01",
        summary="Deweloperska baza PostgreSQL",
        scope="work",
        attributes={
            "environment": "development",
            "secret_ref": "vault://example/dev-postgres-01",
            "allowed_operations": ["read_schema"],
        },
    )
    server = svc.add_entity("environment", "serwer-dev", summary="Serwer deweloperski")

    svc.add_fact(
        me.id,
        "Preferuje zwięzłe odpowiedzi po polsku, z kodem bez zbędnych komentarzy.",
        kind=FactKind.PREFERENCE,
        provenance=Provenance.USER_CONFIRMED,
        source_id=talk.id,
    )
    svc.add_fact(
        me.id,
        "Do nowych backendów preferuje Pythona.",
        kind=FactKind.PREFERENCE,
        about=[python.id],
        source_id=talk.id,
    )
    old = svc.add_fact(
        shop.id,
        "Sklep Demo używa bazy MySQL.",
        kind=FactKind.ATTRIBUTE,
        source_id=talk.id,
    )
    svc.supersede_fact(
        old.id,
        "Sklep Demo używa bazy PostgreSQL (migracja z MySQL zakończona).",
        reason="migracja bazy",
    )
    svc.add_fact(
        shop.id,
        "Wybrano PostgreSQL zamiast MySQL ze względu na JSONB i rozszerzenia.",
        kind=FactKind.DECISION,
        about=[postgres.id],
    )
    svc.add_fact(
        db.id,
        "Baza dev-postgres-01 jest współdzielona; agenci mogą tylko czytać schemat.",
        kind=FactKind.RULE,
    )
    svc.add_fact(
        tasks.id,
        "Zadaniownik jest na etapie projektowania API.",
        kind=FactKind.STATE,
    )

    svc.relate(me.id, "owns", shop.id)
    svc.relate(me.id, "owns", tasks.id)
    svc.relate(me.id, "prefers", python.id)
    svc.relate(shop.id, "uses", db.id)
    svc.relate(tasks.id, "uses", python.id)
    svc.relate(db.id, "runs_on", server.id)
    svc.relate(db.id, "x:instance_of", postgres.id)
