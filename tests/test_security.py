from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import anyio
import httpx2
import pytest
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client

from cortex.config import Config
from cortex.demo import load_demo
from cortex.governance import GovernanceService
from cortex.mcp_server import build_server, sqlite_factory
from cortex.models import FactKind, IntegrationMode, Provenance
from cortex.reader import AccessError
from cortex.security import IntegrationService, Principal, hash_token
from cortex.service import CortexError, MemoryService
from cortex.store.sqlite import SqliteStore


def test_integration_tokens(store: SqliteStore) -> None:
    service = IntegrationService(store)
    integration, token = service.add("codex", IntegrationMode.READ, ["global", "project:*"])
    assert token.startswith("ctx_") and integration.token_hash == hash_token(token)
    assert token not in str(store.list_integrations())
    with pytest.raises(CortexError):
        service.add("codex")
    with pytest.raises(CortexError):
        service.add("zly", scopes=["projekt:x"])

    found = service.authenticate(token)
    assert found is not None and found.name == "codex" and found.last_used_at is not None
    assert service.authenticate("ctx_" + "x" * 43) is None
    assert service.authenticate("nie-token") is None

    _, new = service.rotate("codex")
    assert service.authenticate(token) is None and service.authenticate(new) is not None
    service.revoke("codex")
    assert service.authenticate(new) is None


def test_principal_restrict() -> None:
    base = Principal("laptop", IntegrationMode.WRITE, ("global", "project:*"))
    narrowed = base.restrict(["project:sklep"], read_only=True)
    assert narrowed.scopes == ("project:sklep",) and narrowed.mode == IntegrationMode.READ
    with pytest.raises(AccessError):
        base.restrict(["work"])
    assert base.actor == "agent:laptop"


def test_auto_accept_only_safe_proposals(svc: MemoryService) -> None:
    load_demo(svc)
    writer = Principal("laptop", IntegrationMode.WRITE)
    gov = GovernanceService(MemoryService(svc.store, svc.config, actor=writer.actor))

    safe = gov.auto_accept(
        gov.propose_fact("Zadaniownik", "Zadaniownik ma CI w GitHub Actions.", FactKind.ATTRIBUTE),
        writer,
    )
    assert safe.status == "accepted" and safe.result_id

    rule = gov.auto_accept(gov.propose_fact("Ja", "Nie używa Javy.", FactKind.RULE), writer)
    assert rule.status == "proposed"  # zasady zawsze czekają na człowieka

    guess = gov.auto_accept(
        gov.propose_fact(
            "Zadaniownik", "Zadaniownik pewnie używa Redisa.", provenance=Provenance.HYPOTHESIS
        ),
        writer,
    )
    assert guess.status == "proposed"

    conflict = gov.auto_accept(
        gov.propose_fact("Sklep Demo", "Sklep Demo używa bazy MariaDB.", FactKind.ATTRIBUTE),
        writer,
    )
    assert conflict.status == "proposed" and conflict.possible_conflicts

    proposer = Principal("other", IntegrationMode.PROPOSE)
    plain = gov.auto_accept(
        gov.propose_fact("Zadaniownik", "Zadaniownik ma Makefile.", FactKind.ATTRIBUTE), proposer
    )
    assert plain.status == "proposed"


def _call(server: Any, tool: str, args: dict[str, Any]) -> Any:
    async def go() -> Any:
        async with Client(server) as client:
            return await client.call_tool(tool, args)

    return anyio.run(go)


def test_stdio_principal_and_audit(tmp_path: Path) -> None:
    db = tmp_path / "a.db"
    store = SqliteStore(db)
    load_demo(MemoryService(store, Config(db_path=db)))
    store.close()
    reader = Principal("reader", IntegrationMode.READ)
    server = build_server(sqlite_factory(str(db)), principal=reader)
    assert not _call(server, "get_context", {"task": "baza"}).is_error

    writer = Principal("laptop", IntegrationMode.PROPOSE, ("global",))
    server = build_server(sqlite_factory(str(db)), principal=writer)
    denied = _call(server, "get_entity", {"ref": "Sklep Demo"})
    assert denied.is_error

    store = SqliteStore(db)
    try:
        entries = store.list_audit()
        assert [e.operation for e in entries] == ["get_entity", "get_context"]
        assert entries[0].ok is False and entries[0].actor == "agent:laptop"
        assert entries[1].object_ids  # id faktów z kontekstu, bez treści
        assert all("PostgreSQL" not in (e.detail or "") for e in entries)
    finally:
        store.close()


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_http_requires_token(tmp_path: Path) -> None:
    db = tmp_path / "h.db"
    store = SqliteStore(db)
    load_demo(MemoryService(store, Config(db_path=db)))
    _, writer = IntegrationService(store).add("laptop", IntegrationMode.PROPOSE)
    _, reader = IntegrationService(store).add("phone", IntegrationMode.READ, ["global"])
    store.close()

    port = _free_port()
    env = {**os.environ, "CORTEX_DB": str(db)}
    proc = subprocess.Popen(
        [sys.executable, "-m", "cortex", "mcp", "-t", "http", "--port", str(port)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{port}/mcp"
    try:
        for _ in range(100):
            try:
                httpx2.get(f"http://127.0.0.1:{port}/", timeout=0.5)
                break
            except httpx2.TransportError:
                time.sleep(0.1)
        assert httpx2.post(url, json={}).status_code == 401
        assert (
            httpx2.post(url, json={}, headers={"Authorization": "Bearer ctx_nope"}).status_code
            == 401
        )

        async def call(token: str, tool: str, args: dict[str, Any]) -> Any:
            headers = {"Authorization": f"Bearer {token}"}
            async with (
                httpx2.AsyncClient(headers=headers) as http,
                Client(streamable_http_client(url, http_client=http)) as client,
            ):
                return await client.call_tool(tool, args)

        ok = anyio.run(call, writer, "remember", {"content": "Ma kota.", "subject": "Ja"})
        assert ok.structured_content["status"] == "proposed"
        denied = anyio.run(call, reader, "remember", {"content": "Ma psa.", "subject": "Ja"})
        assert denied.is_error and "tylko do odczytu" in denied.content[0].text
        hidden = anyio.run(call, reader, "get_entity", {"ref": "Sklep Demo"})
        assert hidden.is_error
    finally:
        proc.terminate()
        proc.wait(timeout=10)
