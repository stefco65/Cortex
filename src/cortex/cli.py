"""Interfejs wiersza poleceń Cortex (zadanie 1.10)."""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import sys
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, is_dataclass
from pathlib import Path
from typing import Annotated, Any, NoReturn

import typer
from pydantic import BaseModel, ValidationError

from cortex import __version__
from cortex.config import load_config
from cortex.context import DEFAULT_BUDGET, Detail, build_context
from cortex.demo import load_demo
from cortex.governance import GovernanceService
from cortex.hooks import Client as HookClient
from cortex.hooks import Event as HookEvent
from cortex.jsonl import export_jsonl, import_jsonl
from cortex.models import (
    Conflict,
    Entity,
    Fact,
    FactKind,
    Integration,
    IntegrationMode,
    ObjectType,
    Proposal,
    ProposalKind,
    ProposalStatus,
    Provenance,
    Relation,
    Revision,
    Sensitivity,
    SourceKind,
    Status,
)
from cortex.reader import MemoryReader
from cortex.security import IntegrationService, Principal
from cortex.service import NOT_DELETED, CortexError, MemoryService
from cortex.store.base import SearchFilters
from cortex.store.sqlite import SqliteStore

app = typer.Typer(help="Cortex: pamięć dla AI.", no_args_is_help=True)
entity_app = typer.Typer(help="Encje: projekty, zasoby, osoby, narzędzia...", no_args_is_help=True)
fact_app = typer.Typer(help="Fakty o encjach.", no_args_is_help=True)
source_app = typer.Typer(help="Źródła wiedzy.", no_args_is_help=True)
app.add_typer(entity_app, name="entity")
app.add_typer(fact_app, name="fact")
app.add_typer(source_app, name="source")


@dataclass
class _State:
    db: str | None = None
    as_json: bool = False
    actor: str = "cli"


state = _State()

ScopeOpt = Annotated[
    list[str] | None,
    typer.Option("--scope", "-s", help="Zakres; można powtarzać, 'project:*' pasuje do prefiksu."),
]
ReasonOpt = Annotated[str | None, typer.Option("--reason", "-r", help="Powód zmiany.")]


# ---------------------------------------------------------------------- pomocnicze


def _fail(message: str) -> NoReturn:
    typer.secho(f"Błąd: {message}", fg=typer.colors.RED, err=True)
    raise typer.Exit(1)


@contextmanager
def _service() -> Iterator[MemoryService]:
    try:
        config = load_config(state.db)
        store = SqliteStore(config.db_path)
    except (ValueError, OSError, sqlite3.Error) as exc:
        _fail(f"{exc} ({state.db or 'domyślna baza'})")
    try:
        yield MemoryService(store, config, actor=state.actor)
    except CortexError as exc:
        _fail(str(exc))
    except ValidationError as exc:
        _fail("; ".join(str(e["msg"]) for e in exc.errors()))
    except ValueError as exc:
        _fail(str(exc))
    finally:
        store.close()


def _plain(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if is_dataclass(value) and not isinstance(value, type):
        return {k: _plain(v) for k, v in asdict(value).items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    return value


def _emit(value: Any, text: Callable[[], None]) -> None:
    if state.as_json:
        typer.echo(json.dumps(_plain(value), ensure_ascii=False, indent=2, default=str))
    else:
        text()


def _echo_all(lines: Iterable[str]) -> Callable[[], None]:
    materialized = list(lines)

    def text() -> None:
        for line in materialized:
            typer.echo(line)

    return text


def _parse_attrs(pairs: list[str] | None) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for pair in pairs or []:
        key, sep, raw = pair.partition("=")
        if not sep or not key:
            _fail(f"Atrybut {pair!r} musi mieć postać klucz=wartość.")
        try:
            result[key] = json.loads(raw)
        except json.JSONDecodeError:
            result[key] = raw
    return result


def _entity_line(e: Entity) -> str:
    status = "" if e.status == Status.ACTIVE else f" [{e.status}]"
    return f"{e.id}  {e.type:<12} {e.name}  ({e.scope}){status}"


def _fact_line(f: Fact) -> str:
    status = "" if f.status == Status.ACTIVE else f" [{f.status}]"
    return f"{f.id}  {f.kind:<10} {f.content}  ({f.scope}, {f.provenance}){status}"


def _relation_line(svc: MemoryService, r: Relation) -> str:
    def name(entity_id: str) -> str:
        entity = svc.store.get_entity(entity_id)
        return entity.name if entity else entity_id

    status = "" if r.status == Status.ACTIVE else f" [{r.status}]"
    return f"{r.id}  {name(r.source_id)} --{r.type}--> {name(r.target_id)}{status}"


# ---------------------------------------------------------------------- globalne


@app.callback()
def main(
    db: Annotated[
        str | None, typer.Option("--db", envvar="CORTEX_DB", help="Ścieżka do pliku bazy.")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Wynik jako JSON.")] = False,
    actor: Annotated[str, typer.Option("--actor", help="Kto wykonuje zmianę.")] = "cli",
) -> None:
    """Cortex: osobista, niezależna od providera pamięć dla AI."""
    state.db, state.as_json, state.actor = db, as_json, actor


@app.command()
def version() -> None:
    """Pokaż wersję Cortex."""
    typer.echo(__version__)


@app.command()
def init() -> None:
    """Utwórz bazę (lub zastosuj brakujące migracje)."""
    with _service() as svc:
        path = getattr(svc.store, "path", "?")
        _emit({"db": path}, lambda: typer.echo(f"Baza gotowa: {path}"))


@app.command()
def demo() -> None:
    """Wypełnij pustą bazę fikcyjnymi danymi demonstracyjnymi."""
    with _service() as svc:
        if not svc.store.is_empty():
            _fail("Dane demo można wczytać tylko do pustej bazy.")
        load_demo(svc)
        typer.echo("Wczytano dane demo. Spróbuj: cortex search postgres")


# ---------------------------------------------------------------------- encje


@entity_app.command("add")
def entity_add(
    type: Annotated[str, typer.Argument(help="Typ encji, np. project, resource, x:własny.")],
    name: Annotated[str, typer.Argument(help="Nazwa encji.")],
    summary: Annotated[str | None, typer.Option("--summary", "-m")] = None,
    alias: Annotated[list[str] | None, typer.Option("--alias", "-a")] = None,
    scope: Annotated[str, typer.Option("--scope", "-s")] = "global",
    sensitivity: Annotated[Sensitivity, typer.Option("--sensitivity")] = Sensitivity.NORMAL,
    attr: Annotated[list[str] | None, typer.Option("--attr", help="klucz=wartość")] = None,
) -> None:
    """Dodaj encję."""
    with _service() as svc:
        entity = svc.add_entity(
            type, name, summary, alias or [], scope, sensitivity, _parse_attrs(attr)
        )
        _emit(entity, lambda: typer.echo(_entity_line(entity)))


@entity_app.command("show")
def entity_show(ref: Annotated[str, typer.Argument(help="Id albo nazwa encji.")]) -> None:
    """Pokaż encję z faktami i relacjami."""
    with _service() as svc:
        entity = svc.resolve_entity(ref)
        facts = svc.list_facts(entity.id)
        relations = svc.relations_of(entity.id)

        def text() -> None:
            typer.echo(_entity_line(entity))
            if entity.aliases:
                typer.echo(f"  aliasy: {', '.join(entity.aliases)}")
            if entity.summary:
                typer.echo(f"  {entity.summary}")
            for key, value in entity.attributes.items():
                typer.echo(f"  {key}: {json.dumps(value, ensure_ascii=False)}")
            typer.echo(f"Fakty ({len(facts)}):")
            for fact in facts:
                typer.echo("  " + _fact_line(fact))
            typer.echo(f"Relacje ({len(relations)}):")
            for relation in relations:
                typer.echo("  " + _relation_line(svc, relation))

        _emit({"entity": entity, "facts": facts, "relations": relations}, text)


@entity_app.command("list")
def entity_list(
    type: Annotated[str | None, typer.Option("--type", "-t")] = None,
    scope: ScopeOpt = None,
    all_: Annotated[bool, typer.Option("--all", help="Także nieaktywne.")] = False,
    limit: Annotated[int, typer.Option("--limit", "-n")] = 100,
) -> None:
    """Wypisz encje."""
    with _service() as svc:
        entities = svc.list_entities(type, scope, all_, limit)
        _emit(entities, _echo_all(_entity_line(e) for e in entities))


@entity_app.command("edit")
def entity_edit(
    ref: Annotated[str, typer.Argument(help="Id albo nazwa encji.")],
    name: Annotated[str | None, typer.Option("--name")] = None,
    summary: Annotated[str | None, typer.Option("--summary", "-m")] = None,
    alias: Annotated[
        list[str] | None, typer.Option("--alias", "-a", help="Zastępuje listę aliasów.")
    ] = None,
    scope: Annotated[str | None, typer.Option("--scope", "-s")] = None,
    sensitivity: Annotated[Sensitivity | None, typer.Option("--sensitivity")] = None,
    attr: Annotated[
        list[str] | None, typer.Option("--attr", help="klucz=wartość; pusta wartość usuwa klucz.")
    ] = None,
    reason: ReasonOpt = None,
) -> None:
    """Zmień encję (tworzy nową wersję)."""
    with _service() as svc:
        entity = svc.resolve_entity(ref)
        changes: dict[str, Any] = {}
        if name is not None:
            changes["name"] = name
        if summary is not None:
            changes["summary"] = summary
        if alias is not None:
            changes["aliases"] = alias
        if scope is not None:
            changes["scope"] = scope
        if sensitivity is not None:
            changes["sensitivity"] = sensitivity
        if attr:
            merged = dict(entity.attributes)
            for key, value in _parse_attrs(attr).items():
                if value == "":
                    merged.pop(key, None)
                else:
                    merged[key] = value
            changes["attributes"] = merged
        updated = svc.update_entity(entity.id, reason=reason, **changes)
        _emit(updated, lambda: typer.echo(_entity_line(updated) + f"  v{updated.version}"))


# ---------------------------------------------------------------------- fakty


@fact_app.command("add")
def fact_add(
    subject: Annotated[str, typer.Argument(help="Id albo nazwa encji głównej.")],
    content: Annotated[str, typer.Argument(help="Treść faktu: jedno samodzielne zdanie.")],
    kind: Annotated[FactKind, typer.Option("--kind", "-k")] = FactKind.NOTE,
    about: Annotated[list[str] | None, typer.Option("--about", help="Inne encje faktu.")] = None,
    scope: Annotated[str | None, typer.Option("--scope", "-s")] = None,
    sensitivity: Annotated[Sensitivity | None, typer.Option("--sensitivity")] = None,
    provenance: Annotated[Provenance, typer.Option("--provenance", "-p")] = (
        Provenance.USER_STATED
    ),
    source: Annotated[str | None, typer.Option("--source", help="Id źródła.")] = None,
) -> None:
    """Dodaj fakt."""
    with _service() as svc:
        fact = svc.add_fact(
            subject, content, kind, about or [], scope, sensitivity, provenance, source
        )
        _emit(fact, lambda: typer.echo(_fact_line(fact)))


@fact_app.command("show")
def fact_show(fact_id: str) -> None:
    """Pokaż fakt ze źródłem."""
    with _service() as svc:
        fact = svc.get(fact_id)
        assert isinstance(fact, Fact)
        source = svc.store.get_source(fact.source_id) if fact.source_id else None

        def text() -> None:
            typer.echo(_fact_line(fact))
            subject = svc.store.get_entity(fact.subject_id)
            typer.echo(f"  o: {subject.name if subject else fact.subject_id}")
            if fact.supersedes_id:
                typer.echo(f"  zastępuje: {fact.supersedes_id}")
            if source:
                typer.echo(f"  źródło: {source.id} {source.kind} {source.title or source.uri}")
            typer.echo(f"  wersja {fact.version}, zmieniono {fact.updated_at:%Y-%m-%d %H:%M}")

        _emit({"fact": fact, "source": source}, text)


@fact_app.command("list")
def fact_list(
    entity: Annotated[str | None, typer.Option("--entity", "-e")] = None,
    scope: ScopeOpt = None,
    all_: Annotated[bool, typer.Option("--all", help="Także nieaktywne.")] = False,
    limit: Annotated[int, typer.Option("--limit", "-n")] = 100,
) -> None:
    """Wypisz fakty."""
    with _service() as svc:
        facts = svc.list_facts(entity, scope, all_, limit)
        _emit(facts, _echo_all(_fact_line(f) for f in facts))


@fact_app.command("correct")
def fact_correct(fact_id: str, content: str, reason: ReasonOpt = None) -> None:
    """Popraw błędny fakt (ten sam id, nowa wersja)."""
    with _service() as svc:
        fact = svc.correct_fact(fact_id, content, reason)
        _emit(fact, lambda: typer.echo(_fact_line(fact) + f"  v{fact.version}"))


@fact_app.command("supersede")
def fact_supersede(fact_id: str, content: str, reason: ReasonOpt = None) -> None:
    """Zastąp fakt nowym (stary trafia do historii jako superseded)."""
    with _service() as svc:
        fact = svc.supersede_fact(fact_id, content, reason)
        _emit(fact, lambda: typer.echo(_fact_line(fact)))


# ---------------------------------------------------------------------- relacje i graf


@app.command()
def relate(
    source: Annotated[str, typer.Argument(help="Encja źródłowa (id albo nazwa).")],
    type: Annotated[str, typer.Argument(help="Typ relacji, np. uses, depends_on, x:własny.")],
    target: Annotated[str, typer.Argument(help="Encja docelowa (id albo nazwa).")],
    scope: Annotated[str | None, typer.Option("--scope", "-s")] = None,
) -> None:
    """Powiąż dwie encje."""
    with _service() as svc:
        relation = svc.relate(source, type, target, scope)
        _emit(relation, lambda: typer.echo(_relation_line(svc, relation)))


@app.command()
def related(
    ref: Annotated[str, typer.Argument(help="Id albo nazwa encji.")],
    type: Annotated[list[str] | None, typer.Option("--type", "-t")] = None,
    depth: Annotated[int, typer.Option("--depth", "-d", min=1, max=3)] = 1,
) -> None:
    """Pokaż encje powiązane (do 3 skoków)."""
    with _service() as svc:
        items = svc.related(ref, type, depth)

        def text() -> None:
            def name(entity_id: str) -> str:
                entity = svc.store.get_entity(entity_id)
                return entity.name if entity else entity_id

            for item in items:
                parent, child = name(item.parent_id), name(item.entity_id)
                link = (
                    f"{parent} --{item.relation_type}--> {child}"
                    if item.direction == "out"
                    else f"{child} --{item.relation_type}--> {parent}"
                )
                typer.echo(f"[{item.depth}] {link}")

        _emit(items, text)


# ---------------------------------------------------------------------- źródła


@source_app.command("add")
def source_add(
    kind: Annotated[SourceKind, typer.Argument()],
    uri: Annotated[str | None, typer.Option("--uri")] = None,
    title: Annotated[str | None, typer.Option("--title")] = None,
    excerpt: Annotated[str | None, typer.Option("--excerpt")] = None,
) -> None:
    """Zarejestruj źródło; jego id podaj potem w 'fact add --source'."""
    with _service() as svc:
        source = svc.add_source(kind, uri, title, excerpt)
        _emit(source, lambda: typer.echo(f"{source.id}  {source.kind}  {title or uri or ''}"))


# ---------------------------------------------------------------------- wyszukiwanie i historia


@app.command()
def search(
    query: str,
    scope: ScopeOpt = None,
    object_type: Annotated[
        list[ObjectType] | None, typer.Option("--object", "-o", help="entity albo fact.")
    ] = None,
    subtype: Annotated[
        list[str] | None, typer.Option("--type", "-t", help="Typ encji albo rodzaj faktu.")
    ] = None,
    all_: Annotated[bool, typer.Option("--all", help="Także nieaktywne.")] = False,
    limit: Annotated[int, typer.Option("--limit", "-n")] = 20,
) -> None:
    """Szukaj w encjach i faktach (pełnotekstowo)."""
    with _service() as svc:
        hits = svc.search(
            query,
            SearchFilters(
                scopes=scope,
                object_types=object_type,
                subtypes=subtype,
                statuses=NOT_DELETED if all_ else (Status.ACTIVE,),
                limit=limit,
            ),
        )

        def text() -> None:
            if not hits:
                typer.echo("Brak wyników.")
            for hit in hits:
                label = hit.title or hit.snippet
                typer.echo(f"{hit.object_id}  {hit.subtype:<12} {label}  ({hit.scope})")

        _emit(hits, text)


@app.command()
def history(object_id: str) -> None:
    """Historia zmian obiektu."""
    with _service() as svc:
        revisions = svc.history(object_id)

        def describe(rev: Revision) -> str:
            snap = rev.snapshot or {}
            body = snap.get("content") or snap.get("name") or ""
            reason = f"  powód: {rev.reason}" if rev.reason else ""
            when = f"{rev.at:%Y-%m-%d %H:%M}"
            return f"v{rev.version}  {when}  {rev.change:<9} {rev.actor}  {body}{reason}"

        _emit(revisions, _echo_all(describe(r) for r in revisions))


def _change_status(action: str, object_id: str, reason: str | None) -> None:
    with _service() as svc:
        obj = getattr(svc, action)(object_id, reason)
        _emit(obj, lambda: typer.echo(f"{obj.id}: {obj.status} (v{obj.version})"))


@app.command()
def archive(object_id: str, reason: ReasonOpt = None) -> None:
    """Zarchiwizuj encję, fakt albo relację."""
    _change_status("archive", object_id, reason)


@app.command()
def restore(object_id: str, reason: ReasonOpt = None) -> None:
    """Przywróć zarchiwizowany obiekt."""
    _change_status("restore", object_id, reason)


@app.command()
def delete(
    object_id: str,
    reason: ReasonOpt = None,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Bez pytania.")] = False,
) -> None:
    """Usuń treść obiektu na stałe (zostaje tylko ślad w historii)."""
    if not yes:
        typer.confirm(f"Trwale usunąć treść {object_id}? Tego nie da się cofnąć.", abort=True)
    _change_status("delete", object_id, reason)


# ---------------------------------------------------------------------- eksport / import


@app.command("export")
def export_cmd(
    file: Annotated[Path | None, typer.Argument(help="Plik wyjściowy; domyślnie stdout.")] = None,
) -> None:
    """Eksportuj całą pamięć do JSONL."""
    with _service() as svc:
        if file is None:
            export_jsonl(svc.store, sys.stdout)
            return
        with file.open("w", encoding="utf-8") as out:
            count = export_jsonl(svc.store, out)
        typer.echo(f"Zapisano {count} obiektów do {file}", err=True)


@app.command("import")
def import_cmd(file: Annotated[Path, typer.Argument(exists=True, dir_okay=False)]) -> None:
    """Importuj JSONL do pustej bazy."""
    with _service() as svc, file.open(encoding="utf-8") as source:
        count = import_jsonl(svc.store, source)
        typer.echo(f"Wczytano {count} obiektów.")


# ---------------------------------------------------------------------- kontekst i MCP


@app.command()
def context(
    task: Annotated[str | None, typer.Argument(help="Opis zadania; pusty = orientacja.")] = None,
    scope: ScopeOpt = None,
    budget: Annotated[int, typer.Option("--budget", "-b", help="Budżet tokenów.")] = (
        DEFAULT_BUDGET
    ),
    detail: Annotated[Detail, typer.Option("--detail", "-d")] = Detail.NORMAL,
) -> None:
    """Podgląd kontekstu, który dostanie agent przez get_context."""
    with _service() as svc:
        pack = build_context(MemoryReader(svc.store), task, scope, budget, detail)
        _emit(pack, lambda: typer.echo(pack.text))


@app.command()
def mcp(
    scope: ScopeOpt = None,
    transport: Annotated[
        str, typer.Option("--transport", "-t", help="stdio albo http (Streamable HTTP).")
    ] = "stdio",
    integration: Annotated[
        str | None,
        typer.Option(
            "--integration",
            "-i",
            envvar="CORTEX_INTEGRATION",
            help="Integracja (tryb i zakresy z `cortex integration add`).",
        ),
    ] = None,
    agent: Annotated[
        str,
        typer.Option(
            "--agent",
            "-a",
            envvar="CORTEX_AGENT",
            help="Nazwa klienta bez integracji (tryb propose).",
        ),
    ] = "mcp",
    read_only: Annotated[
        bool, typer.Option("--read-only", help="Bez narzędzi zapisu (remember, update_fact...).")
    ] = False,
    host: Annotated[str, typer.Option("--host")] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port")] = 8765,
    public_url: Annotated[
        str | None,
        typer.Option(
            "--public-url", help="Adres widziany przez klientów, np. https://cortex.example.com"
        ),
    ] = None,
    allowed_host: Annotated[
        list[str] | None,
        typer.Option(
            "--allowed-host", help="Dozwolony nagłówek Host (ochrona przed DNS rebinding)."
        ),
    ] = None,
) -> None:
    """Uruchom serwer MCP. stdio: lokalny klient; http: zdalnie, z tokenami integracji."""
    try:
        config = load_config(state.db)
    except (ValueError, OSError) as exc:
        _fail(str(exc))
    from cortex.mcp_server import build_server, sqlite_factory

    store = SqliteStore(config.db_path)  # tworzy bazę i stosuje migracje
    try:
        if transport == "stdio":
            if integration:
                try:
                    found = IntegrationService(store).get(integration)
                except CortexError as exc:
                    _fail(str(exc))
                if found.revoked_at is not None:
                    _fail(f"Integracja {integration!r} jest unieważniona.")
                base = Principal.of(found, "mcp-stdio")
            else:
                base = Principal(agent)
            try:
                principal = base.restrict(scope, read_only)
            except CortexError as exc:
                _fail(str(exc))
        elif transport == "http":
            active = [i for i in store.list_integrations() if i.revoked_at is None]
            if not active:
                _fail(
                    "Serwer HTTP wymaga tokenów. Utwórz integrację: "
                    "cortex integration add <nazwa> --mode propose"
                )
            if scope or integration or read_only:
                _fail("Przy HTTP tryb i zakresy wynikają z tokenu integracji.")
        else:
            _fail("Transport musi mieć wartość stdio albo http.")
    finally:
        store.close()

    factory = sqlite_factory(str(config.db_path))
    if transport == "stdio":
        build_server(factory, config=config, principal=principal).run("stdio")
        return

    from mcp.server.transport_security import TransportSecuritySettings

    url = public_url or f"http://{host}:{port}"
    server = build_server(factory, config=config, token_auth=True, public_url=url)
    security = None
    if allowed_host:
        security = TransportSecuritySettings(
            enable_dns_rebinding_protection=True, allowed_hosts=list(allowed_host)
        )
    typer.secho(f"Cortex MCP (HTTP, tokeny integracji): {url}/mcp", err=True)
    server.run("streamable-http", host=host, port=port, transport_security=security)


@app.command()
def ui(
    host: Annotated[str, typer.Option("--host", help="Adres nasłuchu.")] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port")] = 8770,
    allow_remote: Annotated[
        bool,
        typer.Option(
            "--allow-remote",
            help="Zgoda na adres inny niż localhost (tylko za reverse proxy z TLS).",
        ),
    ] = False,
    allowed_host: Annotated[
        list[str] | None,
        typer.Option("--allowed-host", help="Dodatkowy dozwolony nagłówek Host, np. domena."),
    ] = None,
    open_browser: Annotated[
        bool, typer.Option("--open/--no-open", help="Otwórz panel w przeglądarce.")
    ] = False,
) -> None:
    """Panel webowy: wyszukiwarka, encje, graf, kontekst, propozycje, integracje i audyt.

    Klucz panelu (pełne prawa) jest losowany przy starcie albo brany z CORTEX_UI_KEY.
    Token integracji daje podgląd tylko do odczytu w zakresach tej integracji.
    """
    import secrets

    import uvicorn

    from cortex.web import create_app, login_url

    loopback = host in ("127.0.0.1", "localhost", "::1")
    if not loopback and not allow_remote:
        _fail(
            f"Panel na {host} byłby dostępny z sieci. Uruchom go za reverse proxy z TLS "
            "(docs/DEPLOYMENT.md) i dodaj --allow-remote oraz --allowed-host <domena>."
        )
    try:
        config = load_config(state.db)
    except (ValueError, OSError) as exc:
        _fail(str(exc))
    key = os.environ.get("CORTEX_UI_KEY") or secrets.token_urlsafe(24)
    hosts = list(allowed_host or [])
    if not loopback:
        hosts.append(host)
    try:
        application = create_app(config, key, hosts)
    except ValueError as exc:
        _fail(str(exc))
    link = login_url(host, port, key)
    typer.secho(f"Cortex panel: {link}", fg=typer.colors.GREEN, err=True)
    typer.secho("Link zawiera klucz panelu: nie udostępniaj go. Ctrl+C zatrzymuje panel.", err=True)
    if open_browser:
        import webbrowser

        webbrowser.open(link)
    uvicorn.run(application, host=host, port=port, log_level="warning")


# ---------------------------------------------------------------------- integracje i audyt

integration_app = typer.Typer(help="Klienci z tokenami, trybami zapisu i zakresami.")
app.add_typer(integration_app, name="integration")


def _integration_line(i: Integration) -> str:
    scopes = ", ".join(i.scopes) if i.scopes else "wszystkie"
    state_ = f" [unieważniona {i.revoked_at:%Y-%m-%d}]" if i.revoked_at else ""
    used = f", użyta {i.last_used_at:%Y-%m-%d %H:%M}" if i.last_used_at else ""
    return f"{i.name:<16} {i.mode:<8} zakresy: {scopes}  token {i.token_hint}{used}{state_}"


def _show_token(integration: Integration, token: str) -> None:
    _emit(
        {"integration": integration, "token": token},
        _echo_all(
            [
                _integration_line(integration),
                "",
                f"Token (pokazywany tylko raz): {token}",
                "Zapisz go w konfiguracji klienta jako nagłówek Authorization: Bearer <token>.",
            ]
        ),
    )


KindsOpt = Annotated[
    list[FactKind] | None,
    typer.Option("--auto-kind", help="Rodzaje faktów akceptowane automatycznie w trybie write."),
]


@integration_app.command("add")
def integration_add(
    name: str,
    mode: Annotated[IntegrationMode, typer.Option("--mode", "-m")] = IntegrationMode.PROPOSE,
    scope: ScopeOpt = None,
    auto_kind: KindsOpt = None,
) -> None:
    """Utwórz integrację i pokaż jej token."""
    with _service() as svc:
        integration, token = IntegrationService(svc.store).add(name, mode, scope, auto_kind)
        _show_token(integration, token)


@integration_app.command("list")
def integration_list() -> None:
    with _service() as svc:
        items = svc.store.list_integrations()
        _emit(items, _echo_all([_integration_line(i) for i in items] or ["Brak integracji."]))


@integration_app.command("edit")
def integration_edit(
    name: str,
    mode: Annotated[IntegrationMode | None, typer.Option("--mode", "-m")] = None,
    scope: ScopeOpt = None,
    auto_kind: KindsOpt = None,
) -> None:
    """Zmień tryb, zakresy albo rodzaje auto-akceptacji."""
    with _service() as svc:
        integration = IntegrationService(svc.store).update(name, mode, scope, auto_kind)
        _emit(integration, lambda: typer.echo(_integration_line(integration)))


@integration_app.command("rotate")
def integration_rotate(name: str) -> None:
    """Wygeneruj nowy token (stary przestaje działać od razu)."""
    with _service() as svc:
        integration, token = IntegrationService(svc.store).rotate(name)
        _show_token(integration, token)


@integration_app.command("revoke")
def integration_revoke(name: str) -> None:
    """Unieważnij token integracji."""
    with _service() as svc:
        integration = IntegrationService(svc.store).revoke(name)
        _emit(integration, lambda: typer.echo(_integration_line(integration)))


@app.command("audit")
def audit_cmd(
    actor: Annotated[
        str | None, typer.Option("--actor", help="Np. agent:codex (integracja codex).")
    ] = None,
    object_id: Annotated[str | None, typer.Option("--object", "-o")] = None,
    limit: Annotated[int, typer.Option("--limit", "-n")] = 50,
) -> None:
    """Dziennik operacji agentów (bez treści, tylko identyfikatory)."""
    with _service() as svc:
        entries = svc.store.list_audit(actor, object_id, limit)
        lines = [
            f"{e.at:%Y-%m-%d %H:%M:%S}  {e.actor:<16} {e.channel:<9} "
            f"{'ok ' if e.ok else 'ERR'} {e.operation:<16} "
            f"{' '.join(e.object_ids[:3])}{' …' if len(e.object_ids) > 3 else ''}"
            f"{'  ' + e.detail if e.detail else ''}"
            for e in entries
        ]
        _emit(entries, _echo_all(lines or ["Dziennik jest pusty."]))


@app.command()
def backup(
    target: Annotated[Path, typer.Argument(help="Plik kopii, np. kopie/cortex-2026-12-13.db")],
) -> None:
    """Spójna kopia bazy, także gdy serwer działa."""
    if target.exists():
        _fail(f"Plik {target} już istnieje.")
    with _service() as svc:
        store = svc.store
        if not isinstance(store, SqliteStore):
            _fail("Kopia wymaga magazynu SQLite.")
        store.backup(target)
        _emit({"backup": str(target)}, lambda: typer.echo(f"Kopia zapisana: {target}"))


# ---------------------------------------------------------------------- propozycje i konflikty

proposal_app = typer.Typer(help="Propozycje zmian od agentów (kolejka akceptacji).")
conflict_app = typer.Typer(help="Zgłoszone sprzeczności w pamięci.")
app.add_typer(proposal_app, name="proposal")
app.add_typer(conflict_app, name="conflict")


@contextmanager
def _governance() -> Iterator[GovernanceService]:
    with _service() as svc:
        yield GovernanceService(svc)


def _proposal_lines(svc: MemoryService, p: Proposal) -> list[str]:
    data = p.payload
    head = f"{p.id}  {p.kind}  od {p.created_by}  ({p.scope})"
    if p.status != ProposalStatus.PENDING:
        head += f" [{p.status}]"
    lines = [head]
    if p.kind == ProposalKind.NEW_RELATION:
        lines.append(f"    {data['source_name']} --{data['type']}--> {data['target_name']}")
    else:
        if data.get("fact_id"):
            lines.append(f"    fakt:   {data['fact_id']}: {data.get('previous_content', '')}")
        if data.get("subject_id"):
            subject = svc.store.get_entity(data["subject_id"])
            lines.append(f"    encja:  {subject.name if subject else data['subject_id']}")
        elif data.get("new_subject"):
            new = data["new_subject"]
            lines.append(f"    encja:  NOWA {new['type']} {new['name']!r}")
        if data.get("content"):
            kind = f"({data['kind']}, {data['provenance']}) " if data.get("kind") else ""
            lines.append(f"    treść:  {kind}{data['content']}")
    if p.reason:
        lines.append(f"    powód:  {p.reason}")
    if data.get("source"):
        src = data["source"]
        lines.append(f"    źródło: {src.get('title') or src.get('uri') or src['kind']}")
    for dup in p.checks.get("duplicates", []):
        lines.append(
            f"    ! możliwy duplikat {dup['fact_id']} ({dup['similarity']}): {dup['content']}"
        )
    for con in p.checks.get("conflicts", []):
        lines.append(
            f"    ! możliwa sprzeczność {con['fact_id']} ({con['similarity']}): {con['content']}"
        )
    for sim in p.checks.get("similar", []):
        lines.append(
            f"    ? podobne, sprawdź {sim['fact_id']} ({sim['similarity']}): {sim['content']}"
        )
    return lines


@proposal_app.command("list")
def proposal_list(
    all_: Annotated[bool, typer.Option("--all", help="Także rozpatrzone.")] = False,
    limit: Annotated[int, typer.Option("--limit", "-n")] = 50,
) -> None:
    """Propozycje czekające na decyzję."""
    with _governance() as gov:
        items = gov.store.list_proposals(None, limit) if all_ else gov.pending(limit)
        lines = [line for p in items for line in _proposal_lines(gov.svc, p)]
        _emit(items, _echo_all(lines or ["Brak propozycji."]))


@proposal_app.command("show")
def proposal_show(proposal_id: str) -> None:
    """Szczegóły propozycji."""
    with _governance() as gov:
        p = gov.get_proposal(proposal_id)
        _emit(p, _echo_all(_proposal_lines(gov.svc, p)))


@proposal_app.command("accept")
def proposal_accept(
    proposal_id: str,
    content: Annotated[
        str | None, typer.Option("--content", "-c", help="Poprawiona treść.")
    ] = None,
    supersede: Annotated[
        str | None, typer.Option("--supersede", help="Przyjmij jako zastąpienie faktu fct_….")
    ] = None,
    note: Annotated[str | None, typer.Option("--note", "-m")] = None,
) -> None:
    """Zaakceptuj propozycję (wykonuje zmianę z pełną historią)."""
    with _governance() as gov:
        result = gov.accept(proposal_id, content, supersede, note)
        _emit({"result_id": result}, lambda: typer.echo(f"Zaakceptowano: {result}"))


@proposal_app.command("reject")
def proposal_reject(
    proposal_id: str,
    note: Annotated[str | None, typer.Option("--note", "-m")] = None,
    duplicate_of: Annotated[
        str | None, typer.Option("--duplicate-of", help="Odrzuć jako duplikat faktu fct_….")
    ] = None,
) -> None:
    """Odrzuć propozycję."""
    with _governance() as gov:
        p = gov.reject(proposal_id, note, duplicate_of)
        _emit(p, lambda: typer.echo(f"Odrzucono: {p.id} ({p.status})"))


@app.command()
def review() -> None:
    """Przejrzyj kolejkę propozycji: [a]kceptuj, [e]dytuj, [z]astąp, [o]drzuć, [p]omiń, [q]."""
    with _governance() as gov:
        items = gov.pending()
        if not items:
            typer.echo("Brak propozycji do przejrzenia.")
            return
        done = 0
        for number, p in enumerate(items, start=1):
            typer.echo(f"\n[{number}/{len(items)}]")
            for line in _proposal_lines(gov.svc, p):
                typer.echo(line)
            while True:
                choice = typer.prompt("a/e/z/o/p/q", default="p").strip().lower()
                try:
                    if choice == "a":
                        typer.echo(f"  -> {gov.accept(p.id)}")
                    elif choice == "e":
                        text = typer.prompt("  nowa treść", default=p.payload.get("content", ""))
                        typer.echo(f"  -> {gov.accept(p.id, content=text)}")
                    elif choice == "z":
                        conflicts = p.checks.get("conflicts", [])
                        default = conflicts[0]["fact_id"] if conflicts else ""
                        target = typer.prompt("  zastąp fakt", default=default)
                        typer.echo(f"  -> {gov.accept(p.id, supersede=target)}")
                    elif choice == "o":
                        note = typer.prompt("  powód", default="", show_default=False)
                        gov.reject(p.id, note or None)
                        typer.echo("  -> odrzucono")
                    elif choice == "q":
                        typer.echo(f"Rozpatrzono {done} z {len(items)}.")
                        return
                    elif choice != "p":
                        continue
                except CortexError as exc:
                    typer.secho(f"  Błąd: {exc}", fg=typer.colors.RED, err=True)
                    continue
                if choice != "p":
                    done += 1
                break
        typer.echo(f"\nRozpatrzono {done} z {len(items)}.")


def _conflict_lines(svc: MemoryService, c: Conflict) -> list[str]:
    lines = [f"{c.id}  [{c.status}]  od {c.created_by}: {c.reason}"]
    for fact_id in c.fact_ids:
        fact = svc.store.get_fact(fact_id)
        text = f"{fact.content} [{fact.status}]" if fact else "?"
        mark = " (zachowany)" if c.kept_id == fact_id else ""
        lines.append(f"    {fact_id}: {text}{mark}")
    return lines


@conflict_app.command("list")
def conflict_list(all_: Annotated[bool, typer.Option("--all")] = False) -> None:
    """Otwarte konflikty."""
    with _governance() as gov:
        items = gov.store.list_conflicts(None) if all_ else gov.open_conflicts()
        lines = [line for c in items for line in _conflict_lines(gov.svc, c)]
        _emit(items, _echo_all(lines or ["Brak konfliktów."]))


@conflict_app.command("show")
def conflict_show(conflict_id: str) -> None:
    with _governance() as gov:
        c = gov.get_conflict(conflict_id)
        _emit(c, _echo_all(_conflict_lines(gov.svc, c)))


@conflict_app.command("report")
def conflict_report(
    fact_ids: Annotated[list[str], typer.Argument(help="Fakty, które sobie przeczą.")],
    reason: Annotated[str, typer.Option("--reason", "-r")],
) -> None:
    """Zgłoś sprzeczność ręcznie."""
    with _governance() as gov:
        c = gov.report_conflict(fact_ids, reason)
        _emit(c, lambda: typer.echo(f"Zgłoszono: {c.id}"))


@conflict_app.command("dispute")
def conflict_dispute(conflict_id: str) -> None:
    """Oznacz fakty konfliktu jako sporne do czasu rozstrzygnięcia."""
    with _governance() as gov:
        c = gov.mark_disputed(conflict_id)
        _emit(c, lambda: typer.echo(f"Fakty konfliktu {c.id} oznaczone jako sporne."))


@conflict_app.command("resolve")
def conflict_resolve(
    conflict_id: str,
    keep: Annotated[
        str | None, typer.Option("--keep", "-k", help="Fakt, który zostaje; reszta do archiwum.")
    ] = None,
    dismiss: Annotated[
        bool, typer.Option("--dismiss", help="To nie sprzeczność; fakty bez zmian.")
    ] = False,
    note: Annotated[str | None, typer.Option("--note", "-m")] = None,
) -> None:
    """Rozstrzygnij konflikt."""
    if bool(keep) == dismiss:
        _fail("Podaj dokładnie jedno: --keep fct_… albo --dismiss.")
    with _governance() as gov:
        c = gov.resolve_conflict(conflict_id, keep, note)
        _emit(c, lambda: typer.echo(f"Konflikt {c.id}: {c.status}."))


# ---------------------------------------------------------------------- dodatek semantyczny

semantic_app = typer.Typer(
    help="Deduplikacja semantyczna: lokalny model embeddingów (opcjonalny dodatek).",
    no_args_is_help=True,
)
app.add_typer(semantic_app, name="semantic")


@semantic_app.command("status")
def semantic_status() -> None:
    """Czy dodatek jest zainstalowany, jaki model i ile faktów ma wektory."""
    import importlib.util

    from cortex.semantic import SemanticSettings

    with _service() as svc:
        settings = SemanticSettings.of(svc.config)
        stats = svc.store.embedding_stats()
        stale = len(svc.store.stale_embeddings(settings.model)) if stats else 0
        installed = importlib.util.find_spec("fastembed") is not None
        data = {
            "installed": installed,
            "model": settings.model,
            "models_dir": str(settings.models_dir),
            "enabled": bool(stats.get(settings.model)),
            "vectors": stats,
            "stale": stale,
            "duplicate_threshold": settings.duplicate,
            "similar_threshold": settings.similar,
        }

        def text() -> None:
            typer.echo(f"Pakiet fastembed: {'jest' if installed else 'brak'}")
            typer.echo(f"Model:            {settings.model}")
            typer.echo(f"Katalog modeli:   {settings.models_dir}")
            state_text = "włączona" if data["enabled"] else "wyłączona (cortex semantic index)"
            typer.echo(f"Deduplikacja:     {state_text}")
            for model, count in stats.items():
                typer.echo(f"Wektory:          {count} ({model})")
            if stale:
                typer.echo(f"Do przeliczenia:  {stale} (przy następnym zapisie albo index)")
            typer.echo(
                f"Progi:            duplikat {settings.duplicate}, podobne {settings.similar}"
            )

        _emit(data, text)


@semantic_app.command("index")
def semantic_index(
    rebuild: Annotated[bool, typer.Option("--rebuild", help="Przelicz wszystkie wektory.")] = False,
) -> None:
    """Włącza dodatek: pobiera model (raz) i liczy wektory wszystkich aktywnych faktów."""
    from cortex.semantic import SemanticError, SemanticIndex, SemanticSettings

    with _service() as svc:
        settings = SemanticSettings.of(svc.config)
        typer.echo(f"Model {settings.model} (pierwsze uruchomienie pobiera go z sieci)…", err=True)
        try:
            index = SemanticIndex.build(svc.store, svc.config, download=True)
            if rebuild:
                svc.store.delete_embeddings()
            svc.store.prune_embeddings(settings.model)
            count = index.sync()
        except SemanticError as exc:
            _fail(str(exc))
        total = svc.store.embedding_stats().get(settings.model, 0)
        _emit(
            {"embedded": count, "vectors": total, "model": settings.model},
            lambda: typer.echo(
                f"Przeliczono {count} faktów; w indeksie {total}. Deduplikacja semantyczna działa."
            ),
        )


@semantic_app.command("off")
def semantic_off() -> None:
    """Wyłącza dodatek: usuwa wszystkie wektory (model zostaje na dysku)."""
    with _service() as svc:
        removed = svc.store.delete_embeddings()
        _emit({"removed": removed}, lambda: typer.echo(f"Usunięto {removed} wektorów."))


# ---------------------------------------------------------------------- hooki i instalacja


@app.command()
def hook(
    event: Annotated[HookEvent, typer.Argument(help="session-start, prompt albo stop.")],
    client: Annotated[HookClient, typer.Option("--client", "-c")] = HookClient.CLAUDE,
    integration: Annotated[
        str | None, typer.Option("--integration", "-i", envvar="CORTEX_INTEGRATION")
    ] = None,
    scope: ScopeOpt = None,
    budget: Annotated[int, typer.Option("--budget", "-b")] = 1200,
    no_context: Annotated[
        bool,
        typer.Option("--no-context", help="Przy prompt: tylko przechwytywanie, bez kontekstu."),
    ] = False,
) -> None:
    """Obsługa hooka klienta (JSON na stdin). Wywoływane przez Claude Code, Codex, Gemini."""
    from cortex import hooks

    try:
        raw = sys.stdin.read() if not sys.stdin.isatty() else ""
        data = json.loads(raw) if raw.strip() else {}
        if not isinstance(data, dict):
            data = {}
        if event == HookEvent.STOP:
            if hooks.should_nudge(data):
                typer.echo(json.dumps(hooks.stop_output(client), ensure_ascii=False))
            return
        config = load_config(state.db)
        store = SqliteStore(config.db_path)
        try:
            if integration:
                found = IntegrationService(store).get(integration)
                if found.revoked_at is not None:
                    return
                principal = Principal.of(found, f"hook-{client.value}")
            else:
                principal = Principal(
                    client.value, IntegrationMode.READ, channel=f"hook-{client.value}"
                )
            principal = principal.restrict(scope)
            reader = MemoryReader(store, principal.access)
            if event == HookEvent.PROMPT:
                try:
                    db = state.db or os.environ.get("CORTEX_DB")
                    hooks.capture_prompt(store, config, client, data, db)
                except Exception as exc:  # noqa: BLE001 - przechwytywanie nie psuje kontekstu
                    hooks.log_error(f"{client.value} capture: {type(exc).__name__}: {exc}")
                if no_context:
                    return
            handler = hooks.session_start if event == HookEvent.SESSION_START else hooks.prompt
            limit = budget if event == HookEvent.SESSION_START else min(budget, 600)
            text = handler(reader, principal, data, limit)
        finally:
            store.close()
        if text:
            typer.echo(json.dumps(hooks.context_output(client, event, text), ensure_ascii=False))
    except Exception as exc:  # noqa: BLE001 - hook nie może przerwać sesji klienta
        hooks.log_error(f"{client.value} {event.value}: {type(exc).__name__}: {exc}")


@app.command()
def setup(
    clients: Annotated[
        list[HookClient] | None,
        typer.Argument(help="claude, codex, gemini (domyślnie wszystkie trzy)."),
    ] = None,
    integration: Annotated[
        str | None, typer.Option("--integration", "-i", help="Integracja dla MCP i hooków.")
    ] = None,
    no_prompt_context: Annotated[
        bool, typer.Option("--no-prompt-context", help="Bez kontekstu przy każdym poleceniu.")
    ] = False,
    no_nudge: Annotated[
        bool, typer.Option("--no-nudge", help="Bez prośby o zapis ustaleń na koniec sesji.")
    ] = False,
    no_capture: Annotated[
        bool,
        typer.Option("--no-capture", help="Bez hooka przechwytywania wiedzy w locie."),
    ] = False,
    no_instructions: Annotated[
        bool, typer.Option("--no-instructions", help="Nie zmieniaj CLAUDE.md/AGENTS.md/GEMINI.md.")
    ] = False,
    remove: Annotated[bool, typer.Option("--remove", help="Usuń konfigurację Cortex.")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Pokaż, co by się zmieniło.")] = False,
    run_mcp: Annotated[
        bool, typer.Option("--mcp/--no-mcp", help="Zarejestruj serwer MCP przez CLI klienta.")
    ] = True,
    home: Annotated[Path | None, typer.Option("--home", hidden=True)] = None,
) -> None:
    """Podłącz Cortex do klientów: hooki, instrukcje i serwer MCP."""
    import subprocess

    from cortex.installer import SetupOptions, find_executable, setup_client

    config = load_config(state.db)
    opts = SetupOptions(
        executable=find_executable(),
        db_path=str(config.db_path) if (state.db or os.environ.get("CORTEX_DB")) else None,
        integration=integration,
        prompt_context=not no_prompt_context,
        nudge=not no_nudge,
        capture=not no_capture,
    )
    if integration:
        with _service() as svc:
            IntegrationService(svc.store).get(integration)
    reports = []
    for client in clients or list(HookClient):
        report = setup_client(
            client,
            opts,
            home or Path.home(),
            remove=remove,
            dry_run=dry_run,
            instructions=not no_instructions,
        )
        for command in report.commands:
            binary = command.split()[0]
            if run_mcp and not dry_run and shutil.which(binary):
                done = subprocess.run(command, shell=True, capture_output=True, text=True)
                status = "ok" if done.returncode == 0 else f"błąd: {done.stderr.strip()[:200]}"
                report.notes.append(f"{command} -> {status}")
            else:
                report.notes.append(f"Uruchom ręcznie: {command}")
        reports.append(report)

    def text() -> None:
        prefix = "[dry-run] " if dry_run else ""
        for report in reports:
            typer.echo(f"{prefix}{report.client.value}:")
            for path in report.changed or ["(bez zmian w plikach)"]:
                typer.echo(f"  zmieniono: {path}" if report.changed else f"  {path}")
            for note in report.notes:
                typer.echo(f"  {note}")
        if not no_capture and not remove:
            typer.echo(
                "Wiedza w locie: hook prompt przekazuje polecenia do Cortex, gdy przechwytywanie "
                "jest włączone (cortex capture on; stan: cortex capture status)."
            )

    _emit([r.__dict__ for r in reports], text)


@app.command("import-notes")
def import_notes(
    file: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    subject: Annotated[str, typer.Option("--subject", "-e", help="Encja, której dotyczą notatki.")],
    kind: Annotated[FactKind, typer.Option("--kind", "-k")] = FactKind.NOTE,
    scope: Annotated[str | None, typer.Option("--scope", "-s")] = None,
) -> None:
    """Zaimportuj istniejące notatki (np. pamięć z CLAUDE.md) jako propozycje do przeglądu.

    Każdy punkt listy albo niepusty wiersz staje się jedną propozycją; nagłówki i bloki kodu
    są pomijane. Akceptacja: cortex review."""
    from cortex.governance import GovernanceService as Gov

    lines = _note_lines(file.read_text(encoding="utf-8"))
    with _service() as svc:
        importer = MemoryService(svc.store, svc.config, actor="agent:import")
        gov = Gov(importer)
        counts: dict[str, int] = {}
        skipped: list[str] = []
        for line in lines:
            try:
                result = gov.propose_fact(
                    subject,
                    line,
                    kind=kind,
                    scope=scope,
                    provenance=Provenance.FROM_SOURCE,
                    source={"kind": "import", "title": file.name, "uri": str(file.resolve())},
                    reason=f"import z {file.name}",
                )
                counts[result.status] = counts.get(result.status, 0) + 1
            except CortexError as exc:
                skipped.append(f"{line[:60]}: {exc}")
        summary = {"lines": len(lines), "results": counts, "skipped": skipped}

        def text() -> None:
            typer.echo(
                f"Wierszy: {len(lines)}; propozycje: {counts.get('proposed', 0)}, "
                f"duplikaty: {counts.get('duplicate', 0)}, "
                f"już zgłoszone: {counts.get('already_proposed', 0)}, pominięte: {len(skipped)}."
            )
            for item in skipped:
                typer.echo(f"  pominięto: {item}")
            typer.echo("Przejrzyj: cortex review")

        _emit(summary, text)


@app.command("import-chats")
def import_chats(
    paths: Annotated[
        list[Path] | None,
        typer.Argument(help="Pliki albo katalogi z eksportami i zapisami sesji."),
    ] = None,
    local: Annotated[
        bool,
        typer.Option("--local", help="Sesje Claude Code, Codex i Gemini CLI z tego komputera."),
    ] = False,
    fmt: Annotated[str, typer.Option("--format", "-f", help="auto, chatgpt, claude, ...")] = "auto",
    extractor_name: Annotated[
        str,
        typer.Option(
            "--extractor",
            "-x",
            help="rules (offline, bez modelu) albo claude (Anthropic API, dodatek llm).",
        ),
    ] = "rules",
    model: Annotated[
        str | None, typer.Option("--model", help="Model dla --extractor claude.")
    ] = None,
    profile: Annotated[
        str | None, typer.Option("--profile", help="Encja profilu (domyślnie osoba w global).")
    ] = None,
    since: Annotated[
        str | None, typer.Option("--since", help="Tylko rozmowy od daty RRRR-MM-DD.")
    ] = None,
    limit: Annotated[int | None, typer.Option("--limit", help="Najwyżej tyle rozmów.")] = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Pokaż kandydatów, nic nie zapisuj.")
    ] = False,
    force: Annotated[
        bool, typer.Option("--force", help="Przetwórz też rozmowy zaimportowane wcześniej.")
    ] = False,
) -> None:
    """Zaimportuj historię rozmów (ChatGPT, Claude, Claude Code, Codex, Gemini CLI) jako propozycje.

    Nic nie trafia do pamięci bez akceptacji: przegląd w cortex review albo w panelu.
    Treść rozmów nie jest przechowywana; ponowny import pomija rozmowy już przetworzone."""
    from datetime import UTC, datetime

    from cortex.chats import (
        DEFAULT_LLM_MODEL,
        ChatFormat,
        ChatImporter,
        ClaudeExtractor,
        Extractor,
        RulesExtractor,
        local_sources,
        read_paths,
    )
    from cortex.governance import GovernanceService as Gov

    sources = list(paths or [])
    if local:
        sources += local_sources()
    if not sources:
        _fail("Podaj pliki lub katalogi albo użyj --local.")
    for source in sources:
        if not source.expanduser().exists():
            _fail(f"Nie ma {source}.")
    try:
        chat_format = ChatFormat(fmt)
    except ValueError:
        _fail(f"Nieznany format {fmt!r}. Dozwolone: {', '.join(f.value for f in ChatFormat)}.")
    start = None
    if since:
        try:
            start = datetime.fromisoformat(since).replace(tzinfo=UTC)
        except ValueError:
            _fail("--since w formacie RRRR-MM-DD.")
    extractor: Extractor
    if extractor_name == "rules":
        extractor = RulesExtractor()
    elif extractor_name == "claude":
        try:
            extractor = ClaudeExtractor(model or DEFAULT_LLM_MODEL)
        except RuntimeError as exc:
            _fail(str(exc))
    else:
        _fail("--extractor: rules albo claude.")
    with _service() as svc:
        importer_svc = MemoryService(svc.store, svc.config, actor=f"agent:import-{extractor.name}")
        importer = ChatImporter(Gov(importer_svc), extractor, profile)
        report = importer.run(read_paths(sources, chat_format), dry_run, force, start, limit)

        def text() -> None:
            typer.echo(
                f"Rozmów: {report.conversations} (wcześniej zaimportowane: {report.known}, "
                f"bez kandydatów: {report.empty}); kandydaci: {report.candidates}."
            )
            if dry_run:
                for item in report.preview:
                    typer.echo(f"  [{item['kind']}] {item['subject']}: {item['content']}")
                typer.echo("Podgląd: nic nie zapisano.")
            else:
                r = report.results
                typer.echo(
                    f"Propozycje: {r.get('proposed', 0)}, duplikaty: {r.get('duplicate', 0)}, "
                    f"już zgłoszone: {r.get('already_proposed', 0)}."
                )
                typer.echo("Przejrzyj: cortex review albo panel (cortex ui).")
            for error in report.errors[:20]:
                typer.echo(f"  pominięto: {error}")

        _emit(report, text)


def _note_lines(text: str) -> list[str]:
    result, in_code = [], False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("```"):
            in_code = not in_code
            continue
        if in_code or not line or line.startswith(("#", "<!--", "|", "---")):
            continue
        line = re.sub(r"^([-*+]|\d+[.)])\s+(\[[ xX]\]\s+)?", "", line).strip()
        if len(line) >= 8:
            result.append(line)
    return list(dict.fromkeys(result))


# ---------------------------------------------------------------------- wiedza w locie (ADR 0009)

capture_app = typer.Typer(
    help="Wyodrębnianie wiedzy w locie: każde polecenie analizowane w tle.",
    no_args_is_help=True,
)
app.add_typer(capture_app, name="capture")


def _outcome_line(item: dict[str, Any]) -> str:
    labels = {
        "saved": "zapisano",
        "proposed": "do przeglądu",
        "change": "zmiana do przeglądu",
        "duplicate": "już znane",
        "dropped": "pominięto",
    }
    line = f"  [{labels.get(item['status'], item['status'])}] {item['content']}"
    if item.get("key"):
        line += f"  ({item['key']})"
    if item.get("note"):
        line += f"  ({item['note']})"
    if item.get("id"):
        line += f"  {item['id']}"
    return line


@capture_app.command("on")
def capture_on(
    extractor: Annotated[
        str | None,
        typer.Option("--extractor", "-x", help="claude (Haiku, domyślnie), ollama albo rules."),
    ] = None,
    model: Annotated[str | None, typer.Option("--model", help="Model ekstraktora.")] = None,
    ollama_url: Annotated[str | None, typer.Option("--ollama-url")] = None,
    auto: Annotated[
        bool | None,
        typer.Option(
            "--auto/--review", help="Bezpieczne fakty zapisuj same albo wszystko do review."
        ),
    ] = None,
    min_confidence: Annotated[float | None, typer.Option("--min-confidence")] = None,
    profile: Annotated[str | None, typer.Option("--profile", help="Encja profilu.")] = None,
) -> None:
    """Włącz przechwytywanie (hook prompt w Claude Code, Codex i Gemini oraz cortex ingest)."""
    from cortex.capture import CaptureSettings

    with _service() as svc:
        settings = CaptureSettings.load(svc.store, svc.config)
        settings.enabled = True
        for name, value in (
            ("extractor", extractor),
            ("model", model),
            ("ollama_url", ollama_url),
            ("auto", auto),
            ("min_confidence", min_confidence),
            ("profile", profile),
        ):
            if value is not None:
                setattr(settings, name, value)
        if extractor is not None and model is None:
            settings.model = None
        settings.save(svc.store)
        _emit(
            asdict(settings),
            lambda: typer.echo(
                f"Przechwytywanie włączone: {settings.extractor}"
                + (f" ({settings.model_name})" if settings.model_name else "")
                + (
                    ", bezpieczne fakty zapisywane automatycznie."
                    if settings.auto
                    else ", wszystko do przeglądu."
                )
                + "\nWymaga hooka prompt (cortex setup). "
                + "Sprawdź: cortex ingest 'mam wzrost 195' --wait"
            ),
        )


@capture_app.command("off")
def capture_off() -> None:
    """Wyłącz przechwytywanie (kolejka zostaje, można ją przetworzyć: cortex capture run)."""
    from cortex.capture import CaptureSettings

    with _service() as svc:
        settings = CaptureSettings.load(svc.store, svc.config)
        settings.enabled = False
        settings.save(svc.store)
        _emit(asdict(settings), lambda: typer.echo("Przechwytywanie wyłączone."))


@capture_app.command("status")
def capture_status() -> None:
    """Ustawienia i dzisiejsze liczby: przechwycone, odfiltrowane, zapisane, do przeglądu."""
    from cortex.capture import CaptureSettings, summarize, today_start

    with _service() as svc:
        settings = CaptureSettings.load(svc.store, svc.config)
        totals = summarize(svc.store.list_captures(today_start(), limit=5000))
        data = {"settings": asdict(settings), "today": totals}

        def text() -> None:
            state_ = "włączone" if settings.enabled else "wyłączone"
            typer.echo(
                f"Przechwytywanie: {state_}; ekstraktor {settings.extractor}"
                + (f" ({settings.model_name})" if settings.model_name else "")
                + f"; auto: {'tak' if settings.auto else 'nie'}"
                + f" (rodzaje: {', '.join(settings.auto_kinds)}, "
                + f"pewność ≥ {settings.min_confidence})."
            )
            typer.echo(
                f"Dziś: przechwycono {totals['captured']}, odfiltrowano {totals['skipped']}, "
                f"w kolejce {totals['pending']}, błędy {totals['errors']}; "
                f"zapisano {totals.get('saved', 0)}, do przeglądu "
                f"{totals.get('proposed', 0) + totals.get('change', 0)}, "
                f"już znane {totals.get('duplicate', 0)}."
            )

        _emit(data, text)


@capture_app.command("run")
def capture_run(
    limit: Annotated[int | None, typer.Option("--limit")] = None,
    quiet: Annotated[bool, typer.Option("--quiet", "-q")] = False,
    background: Annotated[bool, typer.Option("--background", hidden=True)] = False,
) -> None:
    """Przetwórz kolejkę (zwykle robi to worker uruchamiany w tle przez hook)."""
    from cortex.capture import CaptureProcessor, WorkerLock

    with WorkerLock() as owned:
        if not owned and background:
            return
        try:
            with _service() as svc:
                reports = CaptureProcessor(svc.store, svc.config).run(limit)
        except Exception as exc:
            if background:
                from cortex.hooks import log_error

                log_error(f"capture run: {type(exc).__name__}: {exc}")
                return
            raise
    if quiet:
        return

    def text() -> None:
        if not reports:
            typer.echo("Kolejka jest pusta.")
        for report in reports:
            typer.echo(
                f"{report.id}: {report.status}" + (f" ({report.reason})" if report.reason else "")
            )
            for outcome in report.outcomes:
                typer.echo(_outcome_line(asdict(outcome)))

    _emit(reports, text)


@capture_app.command("log")
def capture_log(
    limit: Annotated[int, typer.Option("--limit", "-n")] = 20,
    all_: Annotated[bool, typer.Option("--all", help="Także odfiltrowane.")] = False,
) -> None:
    """Ostatnie przechwycenia i ich wyniki (bez treści wypowiedzi)."""
    with _service() as svc:
        rows = svc.store.list_captures(limit=limit * (1 if all_ else 5))
        if not all_:
            rows = [r for r in rows if r["status"] != "skipped"][:limit]
        for row in rows:
            row.pop("text", None)

        def text() -> None:
            for row in rows:
                typer.echo(
                    f"{row['received_at'][:19]} {row['client']} {row['status']}"
                    + (f" ({row['reason']})" if row.get("reason") else "")
                )
                for item in (row.get("result") or {}).get("items", []):
                    typer.echo(_outcome_line(item))

        _emit(rows, text)


@app.command()
def ingest(
    text: Annotated[
        str | None, typer.Argument(help="Tekst; bez argumentu czytany ze stdin.")
    ] = None,
    source: Annotated[str, typer.Option("--source", help="Skąd tekst (nazwa klienta).")] = "cli",
    cwd: Annotated[str | None, typer.Option("--cwd", help="Katalog roboczy (projekt).")] = None,
    session_id: Annotated[str | None, typer.Option("--session")] = None,
    wait: Annotated[
        bool, typer.Option("--wait", "-w", help="Przetwórz od razu i pokaż wynik.")
    ] = False,
    no_filter: Annotated[
        bool, typer.Option("--no-filter", help="Pomiń prefiltr (zawsze pytaj ekstraktor).")
    ] = False,
) -> None:
    """Przekaż wypowiedź do wyodrębniania wiedzy (np. z innego czatu albo skryptu)."""
    from cortex.capture import CaptureProcessor, spawn_worker
    from cortex.capture import ingest as do_ingest

    body = text if text is not None else (sys.stdin.read() if not sys.stdin.isatty() else "")
    if not body.strip():
        _fail("Podaj tekst albo przekaż go na stdin.")
    with _service() as svc:
        result = do_ingest(
            svc.store,
            body,
            client=source,
            session_id=session_id,
            cwd=cwd,
            config=svc.config,
            use_filter=not no_filter,
        )
        data: dict[str, Any] = asdict(result)
        if result.status == "pending" and wait:
            reports = CaptureProcessor(svc.store, svc.config).run()
            mine = [r for r in reports if r.id == result.id]
            if mine:
                data["status"] = mine[0].status
                data["reason"] = mine[0].reason or data["reason"]
                data["outcomes"] = [asdict(o) for o in mine[0].outcomes]
        elif result.status == "pending":
            spawn_worker(state.db or os.environ.get("CORTEX_DB"))

    def text_out() -> None:
        if data["status"] == "skipped":
            typer.echo(f"Odfiltrowano ({data['reason']}): nic do zapamiętania.")
            return
        if data["status"] == "pending":
            typer.echo(f"W kolejce ({data['reason']}); przetwarzanie w tle.")
            return
        typer.echo(f"{data['status']}" + (f" ({data['reason']})" if data.get("reason") else ""))
        for item in data.get("outcomes", []):
            typer.echo(_outcome_line(item))

    _emit(data, text_out)
