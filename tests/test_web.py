"""Panel webowy (etap 4): logowanie, bezpieczeństwo i operacje przez HTTP."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from cortex.config import Config
from cortex.demo import load_demo
from cortex.governance import GovernanceService
from cortex.models import FactKind, IntegrationMode, ProposalStatus, Sensitivity, Status
from cortex.security import IntegrationService
from cortex.service import MemoryService
from cortex.store.sqlite import SqliteStore
from cortex.web import create_app, login_url

KEY = "test-owner-key-0123456789"
BASE = "http://127.0.0.1:8770"


@pytest.fixture
def db(tmp_path: Path) -> Path:
    path = tmp_path / "cortex.db"
    store = SqliteStore(path)
    svc = MemoryService(store, Config(db_path=path), actor="test")
    load_demo(svc)
    store.close()
    return path


@pytest.fixture
def config(db: Path) -> Config:
    return Config(db_path=db)


@pytest.fixture
def anon(config: Config) -> TestClient:
    return TestClient(create_app(config, KEY), base_url=BASE, follow_redirects=False)


@pytest.fixture
def owner(anon: TestClient) -> TestClient:
    response = anon.post("/login", data={"key": KEY, "next": "/search"})
    assert response.status_code == 303
    return anon


def csrf(client: TestClient, path: str = "/search") -> str:
    page = client.get(path).text
    match = re.search(r'name="csrf" value="([^"]+)"', page)
    assert match, page[:500]
    return match.group(1)


def open_store(db: Path) -> tuple[SqliteStore, MemoryService]:
    store = SqliteStore(db)
    return store, MemoryService(store, Config(db_path=db), actor="agent:test")


def entity_id(db: Path, name: str) -> str:
    store, svc = open_store(db)
    try:
        return svc.resolve_entity(name).id
    finally:
        store.close()


# ---------------------------------------------------------------------- dostęp


def test_requires_login(anon: TestClient) -> None:
    response = anon.get("/search?q=x")
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login?next=")
    assert anon.get("/api/graph?focus=x").status_code == 401
    assert anon.get("/search", headers={"HX-Request": "true"}).headers["HX-Redirect"] == "/login"


def test_wrong_key_rejected_and_audited(anon: TestClient, db: Path) -> None:
    response = anon.post("/login", data={"key": "nie-ten-klucz"})
    assert response.status_code == 401
    assert "cortex_session" not in response.cookies
    store = SqliteStore(db)
    entries = store.list_audit()
    store.close()
    assert entries[0].operation == "login" and not entries[0].ok


def test_login_by_link_sets_strict_cookie(anon: TestClient) -> None:
    response = anon.get(f"/login?key={KEY}&next=/graph")
    assert response.status_code == 303
    assert response.headers["location"] == "/graph"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie


def test_open_redirect_blocked(anon: TestClient) -> None:
    response = anon.post("/login", data={"key": KEY, "next": "//evil.example/x"})
    assert response.headers["location"] == "/"


def test_unknown_host_rejected(config: Config) -> None:
    client = TestClient(create_app(config, KEY), base_url="http://evil.example")
    assert client.get("/login").status_code == 421
    extra = TestClient(
        create_app(config, KEY, ["cortex.example.com"]), base_url="https://cortex.example.com"
    )
    assert extra.get("/login").status_code == 200


def test_security_headers(owner: TestClient) -> None:
    response = owner.get("/search")
    assert "script-src 'self'" in response.headers["content-security-policy"]
    assert "unsafe-eval" not in response.headers["content-security-policy"]
    assert response.headers["x-frame-options"] == "DENY"


def test_post_without_csrf_rejected(owner: TestClient) -> None:
    response = owner.post("/entity", data={"type": "project", "name": "Bez CSRF"})
    assert response.status_code == 403
    response = owner.post("/entity", data={"type": "project", "name": "Zły CSRF", "csrf": "zly"})
    assert response.status_code == 403


def test_short_key_refused(config: Config) -> None:
    with pytest.raises(ValueError):
        create_app(config, "krotki")


def test_login_url_uses_localhost() -> None:
    assert login_url("127.0.0.1", 8770, "a b") == "http://localhost:8770/login?key=a%20b"


def test_logout(owner: TestClient) -> None:
    token = csrf(owner)
    assert owner.post("/logout", data={"csrf": token}).status_code == 303
    assert owner.get("/search").status_code == 303


# ---------------------------------------------------------------------- tokeny integracji


def test_integration_token_is_read_only_and_scoped(anon: TestClient, db: Path) -> None:
    store = SqliteStore(db)
    _, token = IntegrationService(store).add(
        "claude", IntegrationMode.WRITE, ["project:sklep-demo"]
    )
    store.close()
    assert anon.post("/login", data={"key": token}).status_code == 303
    page = anon.get("/search?q=PostgreSQL").text
    assert "Sklep Demo" in page
    assert "Zadaniownik" not in anon.get("/search").text  # inny projekt: niewidoczny
    assert "integracja claude" in page
    assert anon.get("/proposals").status_code == 403
    assert anon.get("/integrations").status_code == 403
    sklep = entity_id(db, "Sklep Demo")
    token_csrf = csrf(anon, f"/entity/{sklep}")
    response = anon.post(
        f"/entity/{sklep}/fact", data={"content": "Próba zapisu", "csrf": token_csrf}
    )
    assert response.status_code == 403
    zadaniownik = entity_id(db, "Zadaniownik")
    assert anon.get(f"/entity/{zadaniownik}").status_code == 404


def test_revoked_token_cannot_log_in(anon: TestClient, db: Path) -> None:
    store = SqliteStore(db)
    service = IntegrationService(store)
    _, token = service.add("stary")
    service.revoke("stary")
    store.close()
    assert anon.post("/login", data={"key": token}).status_code == 401


# ---------------------------------------------------------------------- przeglądanie


def test_pages_render(owner: TestClient, db: Path) -> None:
    sklep = entity_id(db, "Sklep Demo")
    for path in [
        "/search",
        "/search?q=postgres",
        "/search?type=fact&status=all",
        "/search?subtype=project&type=entity",
        f"/entity/{sklep}",
        f"/entity/{sklep}?all=1",
        "/graph",
        f"/graph?focus={sklep}&depth=3",
        "/context",
        "/context?task=baza+danych&budget=800&detail=full",
        "/proposals?status=all",
        "/conflicts?status=all",
        "/integrations",
        "/audit",
        "/entity/new",
    ]:
        response = owner.get(path)
        assert response.status_code == 200, (path, response.text[:300])


def test_search_highlights_and_filters(owner: TestClient) -> None:
    page = owner.get("/search?q=PostgreSQL").text
    assert "<mark>" in page
    partial = owner.get(
        "/search?q=PostgreSQL&type=entity",
        headers={"HX-Request": "true", "HX-Target": "results"},
    ).text
    assert "<html" not in partial and "PostgreSQL" in partial
    assert "Sklep Demo używa" not in partial  # tylko encje


def test_search_escapes_content(owner: TestClient, db: Path) -> None:
    store, svc = open_store(db)
    svc.add_fact("Python", "Uwaga <script>alert(1)</script> w treści")
    store.close()
    page = owner.get("/search?q=uwaga").text
    assert "<script>alert" not in page
    assert "&lt;script&gt;" in page


def test_owner_sees_restricted(owner: TestClient, db: Path) -> None:
    store, svc = open_store(db)
    svc.add_entity("resource", "Sejf", scope="private", sensitivity=Sensitivity.RESTRICTED)
    store.close()
    assert "Sejf" in owner.get("/search?q=sejf").text
    assert "Sejf" in owner.get("/search?q=sejf&scope=private").text


def test_graph_api(owner: TestClient, db: Path) -> None:
    sklep = entity_id(db, "Sklep Demo")
    data = owner.get(f"/api/graph?focus={sklep}&depth=2").json()
    ids = {n["id"] for n in data["nodes"]}
    assert all(e["source"] in ids and e["target"] in ids for e in data["edges"])
    assert [n["id"] for n in data["nodes"] if n.get("focus")] == [sklep]
    one = owner.get(f"/api/graph?focus={sklep}&depth=1&rtype=uses").json()
    relations = {(e["type"], e["label"]) for e in one["edges"] if e["type"] != "fact"}
    assert relations == {("uses", "używa")}


def test_graph_api_whole_memory_with_facts(owner: TestClient, db: Path) -> None:
    data = owner.get("/api/graph").json()
    by_label = {n["label"]: n for n in data["nodes"]}
    assert {"Ja", "Sklep Demo", "Zadaniownik", "serwer-dev"} <= by_label.keys()
    decision = next(n for label, n in by_label.items() if "ze względu na JSONB" in label)
    linked = {e["target"] for e in data["edges"] if e["source"] == decision["id"]}
    assert linked == {entity_id(db, "Sklep Demo"), entity_id(db, "PostgreSQL")}
    assert not any("używa bazy MySQL" in label for label in by_label)  # zastąpiony
    assert not data["truncated"]


def test_graph_api_respects_scopes(anon: TestClient, db: Path) -> None:
    store = SqliteStore(db)
    _, issued = IntegrationService(store).add("waski", scopes=["project:zadaniownik"])
    store.close()
    anon.post("/login", data={"key": issued, "next": "/search"})
    text = anon.get("/api/graph").text
    assert "Zadaniownik" in text and "Sklep Demo" not in text


def test_fact_peek(owner: TestClient, db: Path) -> None:
    data = owner.get("/api/graph").json()
    fact = next(n for n in data["nodes"] if "JSONB" in n["label"])
    page = owner.get(f"/fact/{fact['id']}/peek").text
    assert "<html" not in page and "Sklep Demo" in page and "PostgreSQL" in page


def test_graph_peek_shows_facts(owner: TestClient, db: Path) -> None:
    page = owner.get(f"/entity/{entity_id(db, 'PostgreSQL')}/peek").text
    assert "<html" not in page
    assert "Wzmianki" in page and "ze względu na JSONB" in page
    sklep = owner.get(f"/entity/{entity_id(db, 'Sklep Demo')}/peek").text
    assert "Decyzje" in sklep and "od użytkownika" in sklep
    assert "używa bazy MySQL" not in sklep  # zastąpione fakty tylko w historii


def test_graph_peek_respects_scopes(anon: TestClient, db: Path) -> None:
    store = SqliteStore(db)
    _, issued = IntegrationService(store).add("waski", scopes=["project:zadaniownik"])
    store.close()
    anon.post("/login", data={"key": issued, "next": "/search"})
    assert anon.get(f"/entity/{entity_id(db, 'Zadaniownik')}/peek").status_code == 200
    assert anon.get(f"/entity/{entity_id(db, 'Sklep Demo')}/peek").status_code == 404


def test_entity_lists_mentions_once(owner: TestClient, db: Path) -> None:
    page = owner.get(f"/entity/{entity_id(db, 'PostgreSQL')}").text
    assert page.count("ze względu na JSONB") == 1


def test_context_preview_as_integration(owner: TestClient, db: Path) -> None:
    store = SqliteStore(db)
    IntegrationService(store).add("waski", scopes=["project:zadaniownik"])
    store.close()
    full = owner.get("/context?task=PostgreSQL&run=1").text
    narrow = owner.get("/context?task=PostgreSQL&run=1&as=waski").text
    assert "Sklep Demo" in full
    assert "Sklep Demo" not in narrow


# ---------------------------------------------------------------------- zapis


def test_entity_and_fact_lifecycle(owner: TestClient, db: Path) -> None:
    token = csrf(owner)
    response = owner.post(
        "/entity",
        data={
            "csrf": token,
            "type": "project",
            "name": "Panel",
            "scope": "project:panel",
            "aliases": "ui, web",
        },
    )
    assert response.status_code == 303
    panel = response.headers["location"].rsplit("/", 1)[1]

    owner.post(
        f"/entity/{panel}/fact",
        data={"csrf": token, "content": "Panel używa MySQL.", "kind": "attribute"},
    )
    owner.post(
        f"/entity/{panel}/relate",
        data={"csrf": token, "type": "uses", "target": "Python"},
    )
    owner.post(
        f"/entity/{panel}/edit",
        data={
            "csrf": token,
            "name": "Panel WWW",
            "type": "project",
            "summary": "UI",
            "aliases": "ui",
            "scope": "project:panel",
            "sensitivity": "normal",
            "reason": "lepsza nazwa",
        },
    )
    store, svc = open_store(db)
    entity = svc.resolve_entity(panel)
    assert entity.name == "Panel WWW" and entity.aliases == ["ui"] and entity.version == 2
    (fact,) = svc.list_facts(panel)
    assert fact.kind == FactKind.ATTRIBUTE and fact.created_by == "panel"
    assert svc.relations_of(panel)[0].type == "uses"
    store.close()

    owner.post(f"/fact/{fact.id}/correct", data={"csrf": token, "content": "Panel używa SQLite."})
    response = owner.post(
        f"/fact/{fact.id}/supersede", data={"csrf": token, "content": "Panel używa Postgres."}
    )
    new_id = response.headers["location"].rsplit("/", 1)[1]
    page = owner.get(f"/fact/{fact.id}").text
    assert "Zastąpiony przez" in page and "korekta" in page

    owner.post(f"/object/{new_id}/archive", data={"csrf": token, "reason": "test"})
    owner.post(f"/object/{new_id}/restore", data={"csrf": token})
    response = owner.post(f"/object/{new_id}/delete", data={"csrf": token, "confirm": "zle"})
    assert response.status_code == 303
    assert "przepisz identyfikator" in owner.get("/search").text
    owner.post(f"/object/{new_id}/delete", data={"csrf": token, "confirm": new_id})

    store, svc = open_store(db)
    old = store.get_fact(fact.id)
    new = store.get_fact(new_id)
    assert old is not None and old.status == Status.SUPERSEDED
    assert old.content == "Panel używa SQLite."
    assert new is not None and new.status == Status.DELETED and new.content == ""
    operations = [a.operation for a in store.list_audit(actor="user:panel")]
    store.close()
    assert {"entity.add", "fact.add", "fact.correct", "fact.supersede", "fact.delete"} <= set(
        operations
    )


def test_validation_error_shows_flash(owner: TestClient) -> None:
    token = csrf(owner)
    response = owner.post(
        "/entity",
        data={"csrf": token, "type": "nieznany", "name": "X", "next": "/entity/new"},
    )
    assert response.headers["location"] == "/entity/new"
    assert "Nieznany typ" in owner.get("/entity/new").text


def test_proposals_accept_edit_and_reject(owner: TestClient, db: Path) -> None:
    store, svc = open_store(db)
    gov = GovernanceService(svc)
    first = gov.propose_fact("Sklep Demo", "Sklep Demo używa Redis.", FactKind.STATE)
    second = gov.propose_fact("Python", "Lubię tabulatory.", FactKind.PREFERENCE)
    store.close()
    assert first.proposal_id and second.proposal_id
    page = owner.get("/proposals").text
    assert "Sklep Demo używa Redis." in page

    token = csrf(owner, "/proposals")
    owner.post(
        f"/proposals/{first.proposal_id}/accept",
        data={"csrf": token, "content": "Sklep Demo używa Redis 7 do cache.", "note": "ok"},
    )
    owner.post(f"/proposals/{second.proposal_id}/reject", data={"csrf": token, "note": "nie"})

    store = SqliteStore(db)
    accepted = store.get_proposal(first.proposal_id)
    rejected = store.get_proposal(second.proposal_id)
    assert accepted is not None and accepted.status == ProposalStatus.ACCEPTED
    assert accepted.decided_by == "panel" and accepted.result_id
    fact = store.get_fact(accepted.result_id)
    assert fact is not None and fact.content == "Sklep Demo używa Redis 7 do cache."
    assert rejected is not None and rejected.status == ProposalStatus.REJECTED
    store.close()


def test_conflict_resolution(owner: TestClient, db: Path) -> None:
    store, svc = open_store(db)
    a = svc.add_fact("Sklep Demo", "Sklep działa na porcie 8000.")
    b = svc.add_fact("Sklep Demo", "Sklep działa na porcie 9000.")
    conflict = GovernanceService(svc).report_conflict([a.id, b.id], "Dwa różne porty")
    store.close()
    assert "Dwa różne porty" in owner.get("/conflicts").text
    token = csrf(owner, "/conflicts")
    owner.post(f"/conflicts/{conflict.id}/dispute", data={"csrf": token})
    store = SqliteStore(db)
    assert store.get_fact(a.id).status == Status.DISPUTED  # type: ignore[union-attr]
    store.close()
    owner.post(f"/conflicts/{conflict.id}/resolve", data={"csrf": token, "keep": b.id})
    store = SqliteStore(db)
    assert store.get_fact(a.id).status == Status.ARCHIVED  # type: ignore[union-attr]
    assert store.get_fact(b.id).status == Status.ACTIVE  # type: ignore[union-attr]
    assert store.get_conflict(conflict.id).kept_id == b.id  # type: ignore[union-attr]
    store.close()


def test_integrations_manage(owner: TestClient, db: Path, anon: TestClient) -> None:
    token = csrf(owner, "/integrations")
    page = owner.post(
        "/integrations",
        data={"csrf": token, "name": "codex", "mode": "read", "scopes": "global, project:*"},
    ).text
    match = re.search(r'value="(ctx_[^"]+)"', page)
    assert match, "token powinien być pokazany raz"
    issued = match.group(1)
    assert issued not in owner.get("/integrations").text

    owner.post(
        "/integrations/codex/edit",
        data={"csrf": token, "mode": "write", "scopes": "global", "auto_kinds": ["note"]},
    )
    store = SqliteStore(db)
    integration = store.get_integration("codex")
    assert integration is not None
    assert integration.mode == IntegrationMode.WRITE and integration.scopes == ["global"]
    assert integration.auto_kinds == [FactKind.NOTE]
    store.close()

    rotated = owner.post("/integrations/codex/rotate", data={"csrf": token}).text
    assert issued not in rotated and "ctx_" in rotated
    owner.post("/integrations/codex/revoke", data={"csrf": token})
    store = SqliteStore(db)
    assert store.get_integration("codex").revoked_at is not None  # type: ignore[union-attr]
    store.close()
    assert "integration.revoke" in owner.get("/audit").text


def test_labels_and_dates_are_polish(owner: TestClient, db: Path) -> None:
    store, svc = open_store(db)
    GovernanceService(svc).propose_fact("Sklep Demo", "Sklep Demo używa Redis.", FactKind.STATE)
    IntegrationService(store).add("codex", IntegrationMode.PROPOSE)
    store.close()
    proposals = owner.get("/proposals").text
    assert "nowy fakt (stan)" in proposals and "new_fact" not in proposals
    integrations = owner.get("/integrations").text
    assert '<option value="propose" selected>przez propozycje</option>' in integrations
    assert re.search(
        r"utworzenie</b>.*\d\d\.\d\d\.\d{4}, \d\d:\d\d",
        owner.get(f"/entity/{entity_id(db, 'Sklep Demo')}").text,
    )


def test_search_keeps_custom_subtype(owner: TestClient) -> None:
    page = owner.get("/search?subtype=x:serwis").text
    assert '<option value="x:serwis" selected>serwis</option>' in page
