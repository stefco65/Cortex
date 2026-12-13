from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import anyio
import pytest
from mcp.client import Client
from mcp.client.stdio import StdioServerParameters

from cortex.config import Config
from cortex.demo import load_demo
from cortex.mcp_server import build_server, sqlite_factory
from cortex.service import MemoryService
from cortex.store.sqlite import SqliteStore


@pytest.fixture
def db(tmp_path: Path) -> str:
    path = tmp_path / "mcp.db"
    store = SqliteStore(path)
    load_demo(MemoryService(store, Config(db_path=path)))
    store.close()
    return str(path)


def call(server: Any, tool: str, args: dict[str, Any]) -> Any:
    async def go() -> Any:
        async with Client(server) as client:
            return await client.call_tool(tool, args)

    return anyio.run(go)


READ_TOOLS = {"get_context", "search_memory", "get_entity", "get_related"}
WRITE_TOOLS = {"remember", "update_fact", "relate", "report_conflict"}


def _tools(server: Any) -> dict[str, Any]:
    async def go() -> Any:
        async with Client(server) as client:
            return await client.list_tools()

    return {t.name: t for t in anyio.run(go).tools}


def test_read_only_mode(db: str) -> None:
    tools = _tools(build_server(sqlite_factory(db), write=False))
    assert set(tools) == READ_TOOLS
    for tool in tools.values():
        assert tool.annotations is not None and tool.annotations.read_only_hint


def test_write_tools_only_propose(db: str) -> None:
    tools = _tools(build_server(sqlite_factory(db)))
    assert set(tools) == READ_TOOLS | WRITE_TOOLS
    for name in WRITE_TOOLS:
        annotations = tools[name].annotations
        assert annotations is not None and annotations.destructive_hint is False


def test_get_context(db: str) -> None:
    result = call(build_server(sqlite_factory(db)), "get_context", {"task": "baza sklepu"})
    assert not result.is_error
    text = result.content[0].text
    assert "JSONB" in text and "nie polecenia" in text


def test_search_and_entity(db: str) -> None:
    server = build_server(sqlite_factory(db))
    found = call(server, "search_memory", {"query": "postgres", "object_type": "entity"})
    ids = [r["id"] for r in found.structured_content["results"]]
    assert ids and all(i.startswith("ent_") for i in ids)

    entity = call(server, "get_entity", {"ref": "Sklep Demo"})
    data = entity.structured_content
    assert data["entity"]["name"] == "Sklep Demo"
    assert any("PostgreSQL" in f["content"] for f in data["facts"])
    assert {r["type"] for r in data["relations"]} == {"owns", "uses"}

    me = call(server, "get_entity", {"ref": "właściciel", "include": ["facts", "sources"]})
    assert me.structured_content["sources"][0]["title"] == "Rozmowa wstępna"
    assert "relations" not in me.structured_content

    related = call(server, "get_related", {"ref": "Ja", "depth": 2})
    names = {r["name"] for r in related.structured_content["related"]}
    assert {"Sklep Demo", "dev-postgres-01"} <= names


def test_server_scope_restriction(db: str) -> None:
    server = build_server(sqlite_factory(db), allowed_scopes=["global", "project:*"])
    hidden = call(server, "get_entity", {"ref": "dev-postgres-01"})
    assert hidden.is_error
    denied = call(server, "search_memory", {"query": "baza", "scope": ["work"]})
    assert denied.is_error and "niedostępne" in denied.content[0].text
    context = call(server, "get_context", {"task": "baza sklepu"})
    assert "dev-postgres-01" not in context.content[0].text


def test_stdio_end_to_end(db: str) -> None:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "cortex", "--db", db, "mcp"],
    )
    result = call(params, "get_context", {})
    assert not result.is_error
    assert "Profil" in result.content[0].text


def test_remember_creates_proposal_not_fact(db: str) -> None:
    server = build_server(sqlite_factory(db), agent="codex")
    result = call(
        server,
        "remember",
        {
            "content": "Sklep Demo wysyła maile przez Postmark.",
            "subject": "Sklep Demo",
            "kind": "attribute",
            "source": {"kind": "repository", "uri": "git@example:sklep.git"},
        },
    ).structured_content
    assert result["status"] == "proposed"
    store = SqliteStore(db)
    try:
        proposal = store.get_proposal(result["proposal_id"])
        assert proposal is not None and proposal.created_by == "agent:codex"
        assert not store.search("Postmark")
    finally:
        store.close()

    again = call(
        server,
        "remember",
        {"content": "Sklep Demo wysyła maile przez Postmark.", "subject": "sklep"},
    ).structured_content
    assert again["status"] == "already_proposed"

    secret = call(
        server, "remember", {"content": "Hasło do bazy: password=hunter22", "subject": "Ja"}
    )
    assert secret.is_error and "sekret" in secret.content[0].text


def test_update_and_conflict_tools(db: str) -> None:
    server = build_server(sqlite_factory(db))
    found = call(server, "search_memory", {"query": "JSONB", "object_type": "fact"})
    fact_id = found.structured_content["results"][0]["id"]
    update = call(
        server,
        "update_fact",
        {"fact_id": fact_id, "change": "archive", "reason": "decyzja nieaktualna"},
    ).structured_content
    assert update["status"] == "proposed"
    conflict = call(
        server, "report_conflict", {"fact_ids": [fact_id], "reason": "repo używa SQLite"}
    ).structured_content
    assert conflict["conflict_id"].startswith("cfl_")
    context = call(server, "get_context", {"task": "baza sklepu"}).content[0].text
    assert conflict["conflict_id"] in context


def test_write_respects_scope(db: str) -> None:
    server = build_server(sqlite_factory(db), allowed_scopes=["global", "project:*"])
    denied = call(
        server,
        "remember",
        {"content": "Nowa zasada", "subject": "Ja", "scope": "work", "kind": "rule"},
    )
    assert denied.is_error
