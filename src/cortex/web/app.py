"""Panel webowy Cortex (etap 4, ARCHITECTURE.md §6).

Lekka aplikacja Starlette + Jinja + HTMX, bez kroku budowania. Korzysta z tych samych
usług co CLI i MCP (:class:`MemoryService`, :class:`GovernanceService`,
:class:`MemoryReader`), więc reguły walidacji, historii i widoczności są wspólne.

Bezpieczeństwo (ARCHITECTURE.md §7):

* domyślnie nasłuchuje tylko na localhost i sprawdza nagłówek ``Host`` (DNS rebinding);
* wejście kluczem właściciela (pełne prawa) albo tokenem integracji (tylko odczyt,
  w granicach zakresów integracji);
* sesja w ciasteczku ``HttpOnly`` + ``SameSite=Strict``, każdy POST wymaga tokenu CSRF;
* CSP bez skryptów inline i bez ``eval``; zmiany z panelu trafiają do audytu.
"""

from __future__ import annotations

import hmac
import json
import secrets
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import jinja2
from markupsafe import Markup, escape
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import FormData
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.templating import Jinja2Templates
from starlette.types import ASGIApp, Receive, Scope, Send

from cortex import __version__
from cortex.config import Config
from cortex.context import DEFAULT_BUDGET, MAX_BUDGET, MIN_BUDGET, Detail, build_context
from cortex.governance import GovernanceService
from cortex.ids import new_id, object_type_of
from cortex.models import (
    AuditEntry,
    ConflictStatus,
    Entity,
    Fact,
    FactKind,
    IntegrationMode,
    ObjectType,
    ProposalStatus,
    Provenance,
    Sensitivity,
    Status,
)
from cortex.reader import MemoryReader, ScopeAccess
from cortex.security import DEFAULT_AUTO_KINDS, IntegrationService, Principal, hash_token
from cortex.service import NOT_DELETED, CortexError, MemoryService, NotFoundError
from cortex.store.base import MemoryStore, SearchHit
from cortex.store.sqlite import MAX_DEPTH, SqliteStore
from cortex.web import labels

HERE = Path(__file__).parent
COOKIE = "cortex_session"
SESSION_TTL = 12 * 3600
UI_ACTOR = "panel"
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1", "[::1]")
MAX_GRAPH_NODES = 600
MAX_GRAPH_FACTS = 1500
CURRENT = (Status.ACTIVE, Status.DISPUTED)

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
    "base-uri 'none'; form-action 'self'"
)


# ---------------------------------------------------------------------- sesje i dostęp


@dataclass(frozen=True)
class OwnerAccess(ScopeAccess):
    """Właściciel w panelu widzi wszystko poza usuniętymi, także ``restricted``."""

    def allows(self, scope: str, sensitivity: Sensitivity, status: Status) -> bool:
        return status != Status.DELETED


@dataclass
class Session:
    owner: bool
    principal: Principal | None = None
    csrf: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    seen: float = field(default_factory=time.monotonic)
    flash: list[tuple[str, str]] = field(default_factory=list)

    @property
    def label(self) -> str:
        if self.owner:
            return "właściciel"
        assert self.principal is not None
        return f"integracja {self.principal.name} (tylko odczyt)"

    @property
    def access(self) -> ScopeAccess:
        if self.owner:
            return OwnerAccess()
        assert self.principal is not None
        return self.principal.access


@dataclass
class PanelSettings:
    config: Config
    owner_key: str
    allowed_hosts: tuple[str, ...] = LOOPBACK_HOSTS
    sessions: dict[str, Session] = field(default_factory=dict)
    failures: list[float] = field(default_factory=list)

    @property
    def key_hash(self) -> str:
        return hash_token(self.owner_key)

    def session_for(self, request: Request) -> Session | None:
        sid = request.cookies.get(COOKIE)
        session = self.sessions.get(sid or "")
        if session is None:
            return None
        if time.monotonic() - session.seen > SESSION_TTL:
            self.sessions.pop(sid or "", None)
            return None
        session.seen = time.monotonic()
        return session


class HostCheckMiddleware:
    """Odrzuca żądania z nieznanym nagłówkiem Host (ochrona przed DNS rebinding)."""

    def __init__(self, app: ASGIApp, allowed: Sequence[str]) -> None:
        self.app = app
        self.allowed = {h.lower() for h in allowed}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and "*" not in self.allowed:
            host = ""
            for name, value in scope.get("headers", []):
                if name == b"host":
                    host = value.decode("latin-1").lower()
                    break
            bare = host.rsplit(":", 1)[0] if not host.endswith("]") else host
            if host not in self.allowed and bare not in self.allowed:
                response = PlainTextResponse("Nieznany nagłówek Host.", status_code=421)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def wrapped(message: Any) -> None:
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                for key, value in (
                    (b"content-security-policy", CSP.encode()),
                    (b"x-frame-options", b"DENY"),
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"cache-control", b"no-store"),
                ):
                    if not any(k.lower() == key for k, _ in headers):
                        headers.append((key, value))
            await send(message)

        await self.app(scope, receive, wrapped)


# ---------------------------------------------------------------------- szablony


def _highlight(snippet: str) -> Markup:
    """Fragment z FTS: ``[słowo]`` -> ``<mark>słowo</mark>`` po escapowaniu reszty."""
    text = str(escape(snippet))
    return Markup(text.replace("[", "<mark>").replace("]", "</mark>"))


def _when(value: Any) -> str:
    """Chwila w czasie lokalnym: ``30.12.2026, 14:05``. Przyjmuje też napis ISO z bazy."""
    if not value:
        return ""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return str(value)
    return str(value.astimezone().strftime("%d.%m.%Y, %H:%M"))


def _day(value: Any) -> str:
    """Sama data, bez przeliczania strefy (np. okres obowiązywania faktu)."""
    return str(value.strftime("%d.%m.%Y")) if value else ""


def _short_id(value: str) -> str:
    """Skrót identyfikatora do gęstych list: ``fct_…9HW0Q5E``."""
    prefix, _, rest = value.partition("_")
    return f"{prefix}_…{rest[-7:]}" if len(rest) > 10 else value


def _url(path: str, **params: Any) -> str:
    clean = {k: v for k, v in params.items() if v not in (None, "", [], False)}
    return path + ("?" + urlencode(clean, doseq=True) if clean else "")


templates = Jinja2Templates(
    env=jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(HERE / "templates")),
        autoescape=True,
        trim_blocks=True,
        lstrip_blocks=True,
    )
)
templates.env.filters["hl"] = _highlight
templates.env.filters["when"] = _when
templates.env.filters["day"] = _day
templates.env.filters["short_id"] = _short_id
templates.env.filters["pl"] = labels.label
templates.env.globals["plural"] = labels.plural
templates.env.globals["known_types"] = tuple(labels.ENTITY_TYPES)
templates.env.filters["tojson_pretty"] = lambda v: json.dumps(
    v, ensure_ascii=False, indent=2, default=str
)
templates.env.globals["url"] = _url
templates.env.globals["version"] = __version__
templates.env.globals["FactKind"] = FactKind
templates.env.globals["Sensitivity"] = Sensitivity
templates.env.globals["Provenance"] = Provenance
templates.env.globals["IntegrationMode"] = IntegrationMode


# ---------------------------------------------------------------------- kontekst żądania


class Forbidden(CortexError):
    pass


class Ctx:
    """Wszystko, czego potrzebuje widok: sesja, magazyn, usługi i renderowanie."""

    def __init__(self, request: Request, settings: PanelSettings, session: Session) -> None:
        self.request = request
        self.settings = settings
        self.session = session
        self.store: MemoryStore = SqliteStore(settings.config.db_path)
        self.reader = MemoryReader(self.store, session.access)
        self.svc = MemoryService(self.store, settings.config, actor=UI_ACTOR)
        self.gov = GovernanceService(self.svc)

    @property
    def owner(self) -> bool:
        return self.session.owner

    def require_owner(self) -> None:
        if not self.owner:
            raise Forbidden("Ta sesja jest tylko do odczytu.")

    def flash(self, message: str, level: str = "ok") -> None:
        self.session.flash.append((level, message))

    def audit(
        self, operation: str, ids: Sequence[str] = (), ok: bool = True, detail: str = ""
    ) -> None:
        self.store.add_audit(
            AuditEntry(
                id=new_id("audit"),
                actor=f"user:{UI_ACTOR}",
                channel="panel",
                operation=operation,
                object_ids=list(dict.fromkeys(i for i in ids if i))[:50],
                ok=ok,
                detail=detail[:300] or None,
            )
        )

    def pending_count(self) -> int:
        return len(self.store.list_proposals([ProposalStatus.PENDING], limit=1000))

    def open_conflicts(self) -> int:
        return len(self.store.list_conflicts([ConflictStatus.OPEN], limit=1000))

    def render(self, name: str, status_code: int = 200, **values: Any) -> Response:
        flashes, self.session.flash[:] = list(self.session.flash), []
        values.update(
            request=self.request,
            session=self.session,
            owner=self.owner,
            csrf=self.session.csrf,
            flashes=flashes,
            nav_pending=self.pending_count() if self.owner else 0,
            nav_conflicts=self.open_conflicts() if self.owner else 0,
        )
        return templates.TemplateResponse(self.request, name, values, status_code=status_code)

    def entity_name(self, entity_id: str | None) -> str:
        if not entity_id:
            return ""
        entity = self.store.get_entity(entity_id)
        return entity.name if entity else entity_id

    def close(self) -> None:
        self.store.close()


def _safe_next(value: str | None, default: str) -> str:
    if value and value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return default


def _redirect(path: str) -> RedirectResponse:
    return RedirectResponse(path, status_code=303)


def _text(form: FormData, key: str) -> str:
    value = form.get(key)
    return value.strip() if isinstance(value, str) else ""


def _list(value: str) -> list[str]:
    return [part.strip() for part in value.replace("\n", ",").split(",") if part.strip()]


Handler = Callable[[Ctx], Response]


def view(settings: PanelSettings, handler: Handler, write: bool = False) -> Any:
    """Opakowuje widok: sesja, CSRF dla POST, połączenie z bazą i obsługa błędów."""

    async def endpoint(request: Request) -> Response:
        session = settings.session_for(request)
        if session is None:
            if request.headers.get("hx-request"):
                return Response(status_code=401, headers={"HX-Redirect": "/login"})
            if request.url.path.startswith("/api/"):
                return JSONResponse({"error": "unauthorized"}, status_code=401)
            target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
            return _redirect(_url("/login", next=target))
        form: FormData | None = None
        if request.method == "POST":
            form = await request.form()
            sent = request.headers.get("x-csrf-token") or _text(form, "csrf")
            if not hmac.compare_digest(sent.encode(), session.csrf.encode()):
                return PlainTextResponse("Nieprawidłowy token CSRF.", status_code=403)
        request.state.form = form

        def run() -> Response:
            ctx = Ctx(request, settings, session)
            try:
                if write:
                    ctx.require_owner()
                return handler(ctx)
            except Forbidden as exc:
                return PlainTextResponse(str(exc), status_code=403)
            except NotFoundError as exc:
                if request.method == "POST":
                    ctx.flash(str(exc), "error")
                    back = form.get("next") if form else None
                    return _redirect(_safe_next(back if isinstance(back, str) else None, "/"))
                return ctx.render("error.html", status_code=404, message=str(exc))
            except (CortexError, ValidationError, ValueError) as exc:
                message = (
                    "; ".join(str(e["msg"]) for e in exc.errors())
                    if isinstance(exc, ValidationError)
                    else str(exc)
                )
                if request.method != "POST":
                    return ctx.render("error.html", status_code=400, message=message)
                ctx.flash(message, "error")
                back = form.get("next") if form else None
                return _redirect(_safe_next(back if isinstance(back, str) else None, "/"))
            finally:
                ctx.close()

        return await run_in_threadpool(run)

    return endpoint


def _form_of(ctx: Ctx) -> FormData:
    form = ctx.request.state.form
    assert form is not None
    return form  # type: ignore[no-any-return]


# ---------------------------------------------------------------------- logowanie


def build_login(settings: PanelSettings) -> tuple[Any, Any, Any]:
    def page(request: Request, error: str | None = None, status: int = 200) -> Response:
        return templates.TemplateResponse(
            request,
            "login.html",
            {
                "request": request,
                "error": error,
                "next": _safe_next(request.query_params.get("next"), "/"),
                "session": None,
                "owner": False,
                "flashes": [],
            },
            status_code=status,
        )

    def start(request: Request, session: Session, next_url: str) -> Response:
        sid = secrets.token_urlsafe(32)
        settings.sessions[sid] = session
        response = _redirect(next_url)
        secure = request.url.scheme == "https"
        response.set_cookie(
            COOKIE, sid, httponly=True, samesite="strict", secure=secure, max_age=SESSION_TTL
        )
        return response

    def check(request: Request, key: str) -> Session | None:
        moment = time.monotonic()
        settings.failures[:] = [t for t in settings.failures if moment - t < 60]
        if len(settings.failures) >= 10:
            return None
        if key and hmac.compare_digest(hash_token(key), settings.key_hash):
            return Session(owner=True)
        store = SqliteStore(settings.config.db_path)
        try:
            with store.transaction():
                integration = IntegrationService(store).authenticate(key)
            ok = integration is not None
            store.add_audit(
                AuditEntry(
                    id=new_id("audit"),
                    actor=f"agent:{integration.name}" if integration else "anonymous",
                    channel="panel",
                    operation="login",
                    ok=ok,
                    detail=None if ok else "nieprawidłowy klucz",
                )
            )
        finally:
            store.close()
        if integration is None:
            settings.failures.append(moment)
            return None
        return Session(owner=False, principal=Principal.of(integration, "panel"))

    async def login_get(request: Request) -> Response:
        key = request.query_params.get("key")
        next_url = _safe_next(request.query_params.get("next"), "/")
        if key:
            session = await run_in_threadpool(check, request, key)
            if session is not None:
                return start(request, session, next_url)
            return page(request, "Nieprawidłowy klucz albo token.", 401)
        return page(request)

    async def login_post(request: Request) -> Response:
        form = await request.form()
        session = await run_in_threadpool(check, request, _text(form, "key"))
        if session is None:
            return page(request, "Nieprawidłowy klucz albo token.", 401)
        next_value = form.get("next")
        return start(
            request, session, _safe_next(next_value if isinstance(next_value, str) else None, "/")
        )

    async def logout(request: Request) -> Response:
        session = settings.session_for(request)
        form = await request.form()
        if session is not None and hmac.compare_digest(
            _text(form, "csrf").encode(), session.csrf.encode()
        ):
            settings.sessions.pop(request.cookies.get(COOKIE, ""), None)
        response = _redirect("/login")
        response.delete_cookie(COOKIE)
        return response

    return login_get, login_post, logout


# ---------------------------------------------------------------------- wyszukiwarka


STATUS_GROUPS: dict[str, list[Status]] = {
    "active": [Status.ACTIVE],
    "inactive": [Status.DISPUTED, Status.SUPERSEDED, Status.ARCHIVED, Status.PROPOSED],
    "all": list(NOT_DELETED),
}


def search_view(ctx: Ctx) -> Response:
    q = ctx.request.query_params
    query = q.get("q", "").strip()
    kind = q.get("type", "")
    subtype = q.get("subtype", "").strip()
    scope = q.get("scope", "").strip()
    status = q.get("status", "active")
    statuses = STATUS_GROUPS.get(status, STATUS_GROUPS["active"])
    limit = max(10, min(int(q.get("limit", "50") or 50), 500))
    reader = ctx.reader.narrow([scope]) if scope else ctx.reader
    if isinstance(ctx.reader.access, OwnerAccess) and scope:
        # zawężenie zakresem nie powinno ukrywać właścicielowi danych restricted
        reader = MemoryReader(ctx.store, _OwnerScoped.of([scope]))
    types = {"entity": [ObjectType.ENTITY], "fact": [ObjectType.FACT]}.get(kind)
    hits: list[SearchHit]
    if query:
        hits = reader.search(
            query,
            object_types=types,
            subtypes=[subtype] if subtype else None,
            statuses=statuses,
            limit=limit,
        )
    else:
        hits = _browse(ctx, reader, kind, subtype, statuses, limit)
    rows = []
    for hit in hits:
        subject = None
        if hit.object_type == ObjectType.FACT:
            fact = ctx.store.get_fact(hit.object_id)
            subject = (fact.subject_id, ctx.entity_name(fact.subject_id)) if fact else None
        rows.append({"hit": hit, "subject": subject})
    values: dict[str, Any] = {
        "rows": rows,
        "q": query,
        "type": kind,
        "subtype": subtype,
        "scope": scope,
        "status": status,
        "limit": limit,
        "entity_types": ctx.settings.config.entity_types,
        "fact_kinds": [k.value for k in FactKind],
    }
    if ctx.request.headers.get("hx-request") and ctx.request.headers.get("hx-target") == "results":
        return ctx.render("_results.html", **values)
    return ctx.render("search.html", **values)


@dataclass(frozen=True)
class _OwnerScoped(ScopeAccess):
    """Zakresy zawężone przez właściciela: filtr zakresu, ale ``restricted`` widoczne."""

    def allows(self, scope: str, sensitivity: Sensitivity, status: Status) -> bool:
        return status != Status.DELETED and self.allows_scope(scope)


def _browse(
    ctx: Ctx,
    reader: MemoryReader,
    kind: str,
    subtype: str,
    statuses: Sequence[Status],
    limit: int,
) -> list[SearchHit]:
    """Bez zapytania: najnowsze encje i fakty z filtrami."""
    hits: list[SearchHit] = []
    scopes = reader.access.sql_scopes()
    if kind in ("", "entity"):
        for e in ctx.store.list_entities(subtype or None, scopes, statuses, limit):
            if reader.visible_entity(e):
                hits.append(
                    SearchHit(
                        e.id,
                        ObjectType.ENTITY,
                        e.type,
                        e.scope,
                        e.status,
                        e.name,
                        e.summary or "",
                        0.0,
                    )
                )
    if kind in ("", "fact"):
        for f in ctx.store.list_facts(None, scopes, statuses, limit):
            if reader.visible_fact(f) and (not subtype or f.kind == subtype):
                hits.append(
                    SearchHit(f.id, ObjectType.FACT, f.kind, f.scope, f.status, "", f.content, 0.0)
                )
    return hits[: limit * (2 if kind == "" else 1)]


# ---------------------------------------------------------------------- encje


def _entity(ctx: Ctx, entity_id: str) -> Entity:
    entity = ctx.reader.get_entity(entity_id)
    if entity is None:
        raise NotFoundError(f"Nie znaleziono encji {entity_id!r}.")
    return entity


def _fact(ctx: Ctx, fact_id: str) -> Fact:
    fact = ctx.reader.get_fact(fact_id)
    if fact is None:
        raise NotFoundError(f"Nie znaleziono faktu {fact_id!r}.")
    return fact


@dataclass
class FactSheet:
    """Fakty o encji: własne w grupach (stała kolejność rodzajów) i wzmianki z innych encji."""

    groups: list[tuple[str, list[Fact]]]
    mentions: list[Fact]
    count: int


def _fact_sheet(ctx: Ctx, entity_id: str, statuses: Sequence[Status]) -> FactSheet:
    facts = ctx.reader.facts_of(entity_id, statuses=statuses, limit=1000)
    own = [f for f in facts if f.subject_id == entity_id]
    groups = [
        (title, rows)
        for kind, title in labels.FACT_GROUPS.items()
        if (rows := [f for f in own if f.kind == kind])
    ]
    return FactSheet(groups, [f for f in facts if f.subject_id != entity_id], len(own))


def _relation_rows(ctx: Ctx, entity_id: str) -> list[dict[str, Any]]:
    rows = []
    for rel in ctx.reader.relations_of(entity_id):
        out = rel.source_id == entity_id
        other = rel.target_id if out else rel.source_id
        rows.append({"type": rel.type, "out": out, "id": other, "name": ctx.entity_name(other)})
    return rows


def entity_peek(ctx: Ctx) -> Response:
    """Fragment do bocznego panelu grafu: streszczenie, fakty i relacje encji."""
    entity = _entity(ctx, ctx.request.path_params["entity_id"])
    return ctx.render(
        "_entity_peek.html",
        entity=entity,
        sheet=_fact_sheet(ctx, entity.id, CURRENT),
        relations=_relation_rows(ctx, entity.id),
    )


def fact_peek(ctx: Ctx) -> Response:
    """Fragment do bocznego panelu grafu: jeden fakt i encje, których dotyczy."""
    fact = _fact(ctx, ctx.request.path_params["fact_id"])
    found = (ctx.reader.get_entity(e) for e in dict.fromkeys([fact.subject_id, *fact.about_ids]))
    return ctx.render("_fact_peek.html", fact=fact, entities=[e for e in found if e])


def entity_view(ctx: Ctx) -> Response:
    entity_id = ctx.request.path_params["entity_id"]
    show_all = ctx.request.query_params.get("all") == "1"
    entity = _entity(ctx, entity_id)
    sheet = _fact_sheet(ctx, entity.id, STATUS_GROUPS["all"] if show_all else CURRENT)
    rel_statuses = NOT_DELETED if show_all else [Status.ACTIVE]
    relations = [
        r
        for r in ctx.store.list_relations(entity.id, rel_statuses)
        if ctx.reader.access.allows_scope(r.scope)
        and ctx.reader.visible_entity(
            ctx.store.get_entity(r.target_id if r.source_id == entity.id else r.source_id)
        )
    ]
    linked = {e for r in relations for e in (r.source_id, r.target_id)}
    others = {e.id: e for e in map(ctx.store.get_entity, linked) if e}
    return ctx.render(
        "entity.html",
        entity=entity,
        sheet=sheet,
        relations=relations,
        others=others,
        history=ctx.store.list_revisions(entity.id),
        show_all=show_all,
        entity_types=ctx.settings.config.entity_types,
        relation_types=ctx.settings.config.relation_types,
        audit=ctx.store.list_audit(object_id=entity.id, limit=20) if ctx.owner else [],
    )


def entity_new(ctx: Ctx) -> Response:
    ctx.require_owner()
    return ctx.render("entity_new.html", entity_types=ctx.settings.config.entity_types)


def entity_create(ctx: Ctx) -> Response:
    form = _form_of(ctx)
    entity = ctx.svc.add_entity(
        _text(form, "type"),
        _text(form, "name"),
        summary=_text(form, "summary") or None,
        aliases=_list(_text(form, "aliases")),
        scope=_text(form, "scope") or "global",
        sensitivity=Sensitivity(_text(form, "sensitivity") or "normal"),
        reason=_text(form, "reason") or None,
    )
    ctx.audit("entity.add", [entity.id])
    ctx.flash(f"Dodano encję {entity.name}.")
    return _redirect(f"/entity/{entity.id}")


def entity_edit(ctx: Ctx) -> Response:
    entity_id = ctx.request.path_params["entity_id"]
    form = _form_of(ctx)
    entity = ctx.svc.update_entity(
        entity_id,
        reason=_text(form, "reason") or None,
        name=_text(form, "name"),
        type=_text(form, "type"),
        summary=_text(form, "summary") or None,
        aliases=_list(_text(form, "aliases")),
        scope=_text(form, "scope"),
        sensitivity=Sensitivity(_text(form, "sensitivity")),
    )
    ctx.audit("entity.update", [entity.id])
    ctx.flash("Zapisano zmiany encji.")
    return _redirect(f"/entity/{entity.id}")


def entity_add_fact(ctx: Ctx) -> Response:
    entity_id = ctx.request.path_params["entity_id"]
    form = _form_of(ctx)
    fact = ctx.svc.add_fact(
        entity_id,
        _text(form, "content"),
        kind=FactKind(_text(form, "kind") or "note"),
        about=_list(_text(form, "about")),
        scope=_text(form, "scope") or None,
        sensitivity=Sensitivity(_text(form, "sensitivity")) if _text(form, "sensitivity") else None,
        provenance=Provenance(_text(form, "provenance") or "user_stated"),
        reason=_text(form, "reason") or None,
    )
    ctx.audit("fact.add", [fact.id, entity_id])
    ctx.flash("Dodano fakt.")
    return _redirect(f"/entity/{entity_id}")


def entity_relate(ctx: Ctx) -> Response:
    entity_id = ctx.request.path_params["entity_id"]
    form = _form_of(ctx)
    target = _text(form, "target")
    rtype = _text(form, "type")
    if _text(form, "direction") == "in":
        relation = ctx.svc.relate(target, rtype, entity_id, reason=_text(form, "reason") or None)
    else:
        relation = ctx.svc.relate(entity_id, rtype, target, reason=_text(form, "reason") or None)
    ctx.audit("relation.add", [relation.id, relation.source_id, relation.target_id])
    ctx.flash("Dodano relację.")
    return _redirect(f"/entity/{entity_id}")


# ---------------------------------------------------------------------- fakty


def fact_view(ctx: Ctx) -> Response:
    fact = _fact(ctx, ctx.request.path_params["fact_id"])
    successors = [
        f
        for f in ctx.store.list_facts(fact.subject_id, None, NOT_DELETED, 1000)
        if f.supersedes_id == fact.id
    ]
    conflicts = ctx.store.list_conflicts(None, fact_id=fact.id)
    source = ctx.store.get_source(fact.source_id) if fact.source_id else None
    return ctx.render(
        "fact.html",
        fact=fact,
        subject=ctx.store.get_entity(fact.subject_id),
        about=[(a, ctx.entity_name(a)) for a in fact.about_ids],
        source=source,
        successors=successors,
        conflicts=conflicts,
        history=ctx.store.list_revisions(fact.id),
        audit=ctx.store.list_audit(object_id=fact.id, limit=20) if ctx.owner else [],
    )


def fact_correct(ctx: Ctx) -> Response:
    fact_id = ctx.request.path_params["fact_id"]
    form = _form_of(ctx)
    fact = ctx.svc.correct_fact(fact_id, _text(form, "content"), _text(form, "reason") or None)
    ctx.audit("fact.correct", [fact.id])
    ctx.flash("Poprawiono treść faktu (korekta, ten sam id).")
    return _redirect(f"/fact/{fact.id}")


def fact_supersede(ctx: Ctx) -> Response:
    fact_id = ctx.request.path_params["fact_id"]
    form = _form_of(ctx)
    new = ctx.svc.supersede_fact(fact_id, _text(form, "content"), _text(form, "reason") or None)
    ctx.audit("fact.supersede", [new.id, fact_id])
    ctx.flash("Fakt zastąpiony nowym; stary został w historii.")
    return _redirect(f"/fact/{new.id}")


def fact_edit(ctx: Ctx) -> Response:
    fact_id = ctx.request.path_params["fact_id"]
    form = _form_of(ctx)
    fact = ctx.svc.update_fact(
        fact_id,
        reason=_text(form, "reason") or None,
        kind=FactKind(_text(form, "kind")),
        scope=_text(form, "scope"),
        sensitivity=Sensitivity(_text(form, "sensitivity")),
        provenance=Provenance(_text(form, "provenance")),
    )
    ctx.audit("fact.update", [fact.id])
    ctx.flash("Zapisano metadane faktu.")
    return _redirect(f"/fact/{fact.id}")


def object_action(ctx: Ctx) -> Response:
    object_id = ctx.request.path_params["object_id"]
    action = ctx.request.path_params["action"]
    form = _form_of(ctx)
    reason = _text(form, "reason") or None
    kind = object_type_of(object_id)
    if kind not in ("entity", "fact", "relation"):
        raise NotFoundError(f"Nieznany obiekt {object_id!r}.")
    ops: dict[str, Callable[[str, str | None], Any]] = {
        "archive": ctx.svc.archive,
        "restore": ctx.svc.restore,
        "delete": ctx.svc.delete,
    }
    if action not in ops:
        raise NotFoundError(f"Nieznana operacja {action!r}.")
    if action == "delete" and _text(form, "confirm") != object_id:
        raise CortexError("Aby usunąć trwale, przepisz identyfikator obiektu.")
    ops[action](object_id, reason)
    ctx.audit(f"{kind}.{action}", [object_id])
    labels = {"archive": "Zarchiwizowano", "restore": "Przywrócono", "delete": "Usunięto"}
    ctx.flash(f"{labels[action]} {object_id}.")
    default = "/search" if action == "delete" else f"/{kind}/{object_id}"
    if kind == "relation":
        default = "/search"
    next_value = form.get("next")
    return _redirect(_safe_next(next_value if isinstance(next_value, str) else None, default))


def history_fragment(ctx: Ctx) -> Response:
    object_id = ctx.request.path_params["object_id"]
    revisions = ctx.reader.history(object_id) if not ctx.owner else ctx.svc.history(object_id)
    return ctx.render("_history.html", history=revisions)


# ---------------------------------------------------------------------- graf


def graph_view(ctx: Ctx) -> Response:
    q = ctx.request.query_params
    focus = q.get("focus", "").strip()
    return ctx.render(
        "graph.html",
        entity=ctx.reader.resolve_entity(focus) if focus else None,
        depth=max(1, min(int(q.get("depth", "2") or 2), MAX_DEPTH)),
        max_depth=MAX_DEPTH,
        entities=ctx.reader.list_entities(limit=MAX_GRAPH_NODES),
    )


def graph_data(ctx: Ctx) -> Response:
    """Węzły i krawędzie grafu: cała pamięć albo (z ``focus``) otoczenie jednej encji."""
    q = ctx.request.query_params
    types = q.getlist("rtype") or None
    focus = q.get("focus", "").strip()
    if focus:
        center = ctx.reader.resolve_entity(focus)
        depth = max(1, min(int(q.get("depth", "1") or 1), MAX_DEPTH))
        ids = {center.id: None}
        ids.update((i.entity_id, None) for i in ctx.reader.related(center.id, types, depth))
        found = [e for e in map(ctx.reader.get_entity, ids) if e]
    else:
        center = None
        found = ctx.reader.list_entities(limit=MAX_GRAPH_NODES + 1)
    entities = {e.id: e for e in found[:MAX_GRAPH_NODES]}
    nodes: list[dict[str, Any]] = [
        {
            "id": e.id,
            "label": e.name,
            "type": e.type,
            "type_label": labels.label(e.type),
            "focus": center is not None and e.id == center.id,
        }
        for e in entities.values()
    ]
    edges: dict[str, dict[str, Any]] = {}
    for entity_id in entities:
        for rel in ctx.reader.relations_of(entity_id):
            if types and rel.type not in types:
                continue
            if rel.source_id in entities and rel.target_id in entities:
                edges[rel.id] = {
                    "source": rel.source_id,
                    "target": rel.target_id,
                    "type": rel.type,
                    "label": labels.label(rel.type),
                }
    facts = [
        f
        for f in ctx.reader.facts_of(statuses=CURRENT, limit=MAX_GRAPH_FACTS + 1)
        if f.subject_id in entities
    ]
    for fact in facts[:MAX_GRAPH_FACTS]:
        nodes.append(
            {
                "id": fact.id,
                "label": fact.content or "",
                "type": "fact",
                "type_label": labels.label(fact.kind),
                "disputed": fact.status == Status.DISPUTED,
            }
        )
        for target in dict.fromkeys([fact.subject_id, *fact.about_ids]):
            if target in entities:
                edges[f"{fact.id}:{target}"] = {
                    "source": fact.id,
                    "target": target,
                    "type": "fact",
                    "label": "",
                }
    return JSONResponse(
        {
            "nodes": nodes,
            "edges": list(edges.values()),
            "truncated": len(found) > MAX_GRAPH_NODES or len(facts) > MAX_GRAPH_FACTS,
        }
    )


# ---------------------------------------------------------------------- podgląd kontekstu


def context_view(ctx: Ctx) -> Response:
    q = ctx.request.query_params
    task = q.get("task", "").strip()
    scope = _list(q.get("scope", ""))
    as_name = q.get("as", "").strip()
    detail = q.get("detail", Detail.NORMAL.value)
    try:
        budget = int(q.get("budget", str(DEFAULT_BUDGET)) or DEFAULT_BUDGET)
    except ValueError:
        budget = DEFAULT_BUDGET
    integrations = ctx.store.list_integrations() if ctx.owner else []
    if not ctx.owner:
        base = MemoryReader(ctx.store, ctx.session.access)
    elif as_name:
        integration = IntegrationService(ctx.store).get(as_name)
        base = MemoryReader(ctx.store, Principal.of(integration, "panel").access)
    else:
        base = MemoryReader(ctx.store)  # jak agent bez ograniczeń zakresu
    pack = None
    if "run" in q or task:
        pack = build_context(base, task or None, scope or None, budget, Detail(detail))
    return ctx.render(
        "context.html",
        pack=pack,
        task=task,
        scope=", ".join(scope),
        budget=budget,
        detail=detail,
        as_name=as_name,
        integrations=integrations,
        min_budget=MIN_BUDGET,
        max_budget=MAX_BUDGET,
        details=[d.value for d in Detail],
    )


# ---------------------------------------------------------------------- propozycje i konflikty


def proposals_view(ctx: Ctx) -> Response:
    ctx.require_owner()
    status = ctx.request.query_params.get("status", "pending")
    statuses = None if status == "all" else [ProposalStatus(status)]
    proposals = ctx.store.list_proposals(statuses, limit=200)
    facts: dict[str, Fact | None] = {}
    for p in proposals:
        for fid in [p.payload.get("fact_id"), p.result_id] + [
            m["fact_id"] for m in p.checks.get("duplicates", []) + p.checks.get("conflicts", [])
        ]:
            if fid and object_type_of(fid) == "fact" and fid not in facts:
                facts[fid] = ctx.store.get_fact(fid)
    names = {
        eid: ctx.entity_name(eid)
        for p in proposals
        for eid in (
            p.payload.get("subject_id"),
            p.payload.get("source_id"),
            p.payload.get("target_id"),
        )
        if eid
    }
    return ctx.render(
        "proposals.html", proposals=proposals, status=status, facts=facts, names=names
    )


def proposal_accept(ctx: Ctx) -> Response:
    proposal_id = ctx.request.path_params["proposal_id"]
    form = _form_of(ctx)
    proposal = ctx.gov.get_proposal(proposal_id)
    content = _text(form, "content")
    if content and content == " ".join(str(proposal.payload.get("content", "")).split()):
        content = ""
    result = ctx.gov.accept(
        proposal_id,
        content=content or None,
        supersede=_text(form, "supersede") or None,
        note=_text(form, "note") or None,
    )
    ctx.audit("proposal.accept", [proposal_id, result])
    ctx.flash("Propozycja przyjęta.")
    return _redirect("/proposals")


def proposal_reject(ctx: Ctx) -> Response:
    proposal_id = ctx.request.path_params["proposal_id"]
    form = _form_of(ctx)
    duplicate_of = _text(form, "duplicate_of") or None
    ctx.gov.reject(proposal_id, note=_text(form, "note") or None, duplicate_of=duplicate_of)
    ctx.audit("proposal.reject", [proposal_id, duplicate_of or ""])
    ctx.flash("Propozycja odrzucona" + (" jako duplikat." if duplicate_of else "."))
    return _redirect("/proposals")


def conflicts_view(ctx: Ctx) -> Response:
    ctx.require_owner()
    status = ctx.request.query_params.get("status", "open")
    statuses = None if status == "all" else [ConflictStatus(status)]
    conflicts = ctx.store.list_conflicts(statuses, limit=200)
    facts = {fid: ctx.store.get_fact(fid) for c in conflicts for fid in c.fact_ids}
    names = {f.subject_id: ctx.entity_name(f.subject_id) for f in facts.values() if f}
    return ctx.render(
        "conflicts.html", conflicts=conflicts, status=status, facts=facts, names=names
    )


def conflict_action(ctx: Ctx) -> Response:
    conflict_id = ctx.request.path_params["conflict_id"]
    action = ctx.request.path_params["action"]
    form = _form_of(ctx)
    if action == "dispute":
        ctx.gov.mark_disputed(conflict_id)
        ctx.flash("Fakty oznaczone jako sporne.")
    elif action == "resolve":
        keep = _text(form, "keep") or None
        ctx.gov.resolve_conflict(conflict_id, keep=keep, note=_text(form, "note") or None)
        ctx.flash("Konflikt rozstrzygnięty." if keep else "Konflikt odrzucony.")
    else:
        raise NotFoundError(f"Nieznana operacja {action!r}.")
    ctx.audit(f"conflict.{action}", [conflict_id])
    return _redirect("/conflicts")


# ---------------------------------------------------------------------- wiedza w locie


def today_view(ctx: Ctx) -> Response:
    """„Co zapamiętałem dziś”: fakty i propozycje z przechwytywania w locie (ADR 0009)."""
    from cortex.capture import CAPTURE_ACTOR, CaptureSettings, summarize, today_start

    ctx.require_owner()
    since = today_start()
    facts = ctx.store.facts_created(since, CAPTURE_ACTOR)
    proposals = [
        p
        for p in ctx.store.list_proposals([ProposalStatus.PENDING], limit=500)
        if p.created_by == CAPTURE_ACTOR
    ]
    captures = [c for c in ctx.store.list_captures(since, limit=500) if c["status"] != "skipped"]
    for c in captures:
        c.pop("text", None)
    names = {f.subject_id: ctx.entity_name(f.subject_id) for f in facts}
    for p in proposals:
        sid = p.payload.get("subject_id")
        if sid:
            names[sid] = ctx.entity_name(sid)
    return ctx.render(
        "today.html",
        facts=facts,
        proposals=proposals,
        captures=captures,
        totals=summarize(ctx.store.list_captures(since, limit=5000)),
        settings=CaptureSettings.load(ctx.store, ctx.settings.config),
        names=names,
    )


# ---------------------------------------------------------------------- integracje i audyt


def integrations_view(ctx: Ctx, new_token: tuple[str, str] | None = None) -> Response:
    ctx.require_owner()
    return ctx.render(
        "integrations.html",
        integrations=ctx.store.list_integrations(),
        new_token=new_token,
        fact_kinds=[k.value for k in FactKind],
        default_auto=[k.value for k in DEFAULT_AUTO_KINDS],
    )


def _auto_kinds(form: FormData) -> list[FactKind]:
    return [FactKind(v) for v in form.getlist("auto_kinds") if isinstance(v, str)]


def integration_add(ctx: Ctx) -> Response:
    form = _form_of(ctx)
    integration, token = IntegrationService(ctx.store).add(
        _text(form, "name"),
        IntegrationMode(_text(form, "mode") or "propose"),
        _list(_text(form, "scopes")) or None,
        _auto_kinds(form),
    )
    ctx.audit("integration.add", [integration.id], detail=integration.name)
    return integrations_view(ctx, (integration.name, token))


def integration_action(ctx: Ctx) -> Response:
    name = ctx.request.path_params["name"]
    action = ctx.request.path_params["action"]
    form = _form_of(ctx)
    service = IntegrationService(ctx.store)
    if action == "edit":
        integration = service.update(
            name,
            IntegrationMode(_text(form, "mode")),
            _list(_text(form, "scopes")),
            _auto_kinds(form),
        )
        ctx.flash(f"Zapisano integrację {name}.")
    elif action == "rotate":
        integration, token = service.rotate(name)
        ctx.audit("integration.rotate", [integration.id], detail=name)
        return integrations_view(ctx, (name, token))
    elif action == "revoke":
        integration = service.revoke(name)
        for sid, session in list(ctx.settings.sessions.items()):
            if session.principal is not None and session.principal.name == name:
                ctx.settings.sessions.pop(sid, None)
        ctx.flash(f"Unieważniono token integracji {name}.")
    else:
        raise NotFoundError(f"Nieznana operacja {action!r}.")
    ctx.audit(f"integration.{action}", [integration.id], detail=name)
    return _redirect("/integrations")


def audit_view(ctx: Ctx) -> Response:
    ctx.require_owner()
    q = ctx.request.query_params
    actor = q.get("actor", "").strip() or None
    object_id = q.get("object", "").strip() or None
    limit = max(10, min(int(q.get("limit", "100") or 100), 1000))
    entries = ctx.store.list_audit(actor=actor, object_id=object_id, limit=limit)
    return ctx.render(
        "audit.html", entries=entries, actor=actor or "", object_id=object_id or "", limit=limit
    )


def home(ctx: Ctx) -> Response:
    return _redirect("/search")


# ---------------------------------------------------------------------- aplikacja


def create_app(
    config: Config,
    owner_key: str,
    allowed_hosts: Sequence[str] | None = None,
) -> Starlette:
    """Tworzy aplikację panelu. ``owner_key`` daje pełne prawa; tokeny integracji odczyt."""
    if len(owner_key) < 16:
        raise ValueError("Klucz panelu musi mieć co najmniej 16 znaków.")
    SqliteStore(config.db_path).close()  # tworzy bazę i stosuje migracje
    hosts = tuple(dict.fromkeys([*LOOPBACK_HOSTS, *(allowed_hosts or ())]))
    settings = PanelSettings(config=config, owner_key=owner_key, allowed_hosts=hosts)
    login_get, login_post, logout = build_login(settings)

    def v(handler: Handler, write: bool = False) -> Any:
        return view(settings, handler, write)

    routes = [
        Route("/login", login_get, methods=["GET"]),
        Route("/login", login_post, methods=["POST"]),
        Route("/logout", logout, methods=["POST"]),
        Route("/", v(home)),
        Route("/search", v(search_view)),
        Route("/entity/new", v(entity_new)),
        Route("/entity", v(entity_create, True), methods=["POST"]),
        Route("/entity/{entity_id}", v(entity_view)),
        Route("/entity/{entity_id}/peek", v(entity_peek)),
        Route("/entity/{entity_id}/edit", v(entity_edit, True), methods=["POST"]),
        Route("/entity/{entity_id}/fact", v(entity_add_fact, True), methods=["POST"]),
        Route("/entity/{entity_id}/relate", v(entity_relate, True), methods=["POST"]),
        Route("/fact/{fact_id}", v(fact_view)),
        Route("/fact/{fact_id}/peek", v(fact_peek)),
        Route("/fact/{fact_id}/correct", v(fact_correct, True), methods=["POST"]),
        Route("/fact/{fact_id}/supersede", v(fact_supersede, True), methods=["POST"]),
        Route("/fact/{fact_id}/edit", v(fact_edit, True), methods=["POST"]),
        Route("/object/{object_id}/history", v(history_fragment)),
        Route("/object/{object_id}/{action}", v(object_action, True), methods=["POST"]),
        Route("/graph", v(graph_view)),
        Route("/api/graph", v(graph_data)),
        Route("/context", v(context_view)),
        Route("/proposals", v(proposals_view)),
        Route("/proposals/{proposal_id}/accept", v(proposal_accept, True), methods=["POST"]),
        Route("/proposals/{proposal_id}/reject", v(proposal_reject, True), methods=["POST"]),
        Route("/conflicts", v(conflicts_view)),
        Route("/today", v(today_view)),
        Route("/conflicts/{conflict_id}/{action}", v(conflict_action, True), methods=["POST"]),
        Route("/integrations", v(integrations_view)),
        Route("/integrations", v(integration_add, True), methods=["POST"]),
        Route("/integrations/{name}/{action}", v(integration_action, True), methods=["POST"]),
        Route("/audit", v(audit_view)),
        Mount("/static", StaticFiles(directory=str(HERE / "static")), name="static"),
    ]
    app = Starlette(
        routes=routes,
        middleware=[
            Middleware(HostCheckMiddleware, allowed=hosts),
            Middleware(SecurityHeadersMiddleware),
        ],
    )
    app.state.settings = settings
    return app


def login_url(host: str, port: int, key: str) -> str:
    shown = "localhost" if host in ("127.0.0.1", "::1", "0.0.0.0", "::") else host
    if ":" in shown and not shown.startswith("["):
        shown = f"[{shown}]"
    return f"http://{shown}:{port}/login?key={quote(key)}"
