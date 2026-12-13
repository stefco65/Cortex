"""Interfejs wiersza poleceń Cortex (zadanie 1.10)."""

from __future__ import annotations

import json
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
from cortex.jsonl import export_jsonl, import_jsonl
from cortex.models import (
    Entity,
    Fact,
    FactKind,
    ObjectType,
    Provenance,
    Relation,
    Revision,
    Sensitivity,
    SourceKind,
    Status,
)
from cortex.reader import MemoryReader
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
    except (ValueError, OSError) as exc:
        _fail(str(exc))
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
    host: Annotated[str, typer.Option("--host")] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port")] = 8765,
) -> None:
    """Uruchom serwer MCP tylko do odczytu (domyślnie stdio dla lokalnych klientów)."""
    try:
        config = load_config(state.db)
    except (ValueError, OSError) as exc:
        _fail(str(exc))
    from cortex.mcp_server import build_server, sqlite_factory

    # Utwórz bazę i zastosuj migracje przed pierwszym wywołaniem narzędzia.
    SqliteStore(config.db_path).close()
    server = build_server(sqlite_factory(str(config.db_path)), allowed_scopes=scope)
    if transport == "stdio":
        server.run("stdio")
    elif transport == "http":
        if host not in ("127.0.0.1", "localhost", "::1"):
            typer.secho(
                "Uwaga: serwer HTTP nie ma jeszcze uwierzytelniania (etap 5). "
                "Nie wystawiaj go poza swój komputer.",
                fg=typer.colors.YELLOW,
                err=True,
            )
        server.run("streamable-http", host=host, port=port)
    else:
        _fail("Transport musi mieć wartość stdio albo http.")
