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


def test_tools_are_read_only(db: str) -> None:
    async def go() -> Any:
        async with Client(build_server(sqlite_factory(db))) as client:
            return await client.list_tools()

    tools = {t.name: t for t in anyio.run(go).tools}
    assert set(tools) == {"get_context", "search_memory", "get_entity", "get_related"}
    for tool in tools.values():
        assert tool.annotations is not None and tool.annotations.read_only_hint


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
