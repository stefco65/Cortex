"""Implementacja magazynu na SQLite (WAL, FTS5, rekurencyjne CTE)."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from importlib import resources
from pathlib import Path
from typing import Any

from cortex.models import (
    AuditEntry,
    Conflict,
    ConflictStatus,
    Entity,
    Fact,
    Integration,
    ObjectType,
    Proposal,
    ProposalStatus,
    Relation,
    Revision,
    Source,
    Status,
)
from cortex.store.base import RelatedItem, SearchFilters, SearchHit, Snapshot

MAX_DEPTH = 3
_TOKEN = re.compile(r"\w+", re.UNICODE)


def normalize(text: str) -> str:
    """Postać do porównań nazw: bez wielkości liter i zbędnych spacji."""
    return " ".join(text.casefold().split())


def _ts(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


class SqliteStore:
    """Magazyn pamięci w jednym pliku SQLite. ``":memory:"`` działa w testach."""

    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        if self.path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")
            self._conn.execute("PRAGMA synchronous = NORMAL")
        self._depth = 0
        self.migrate()

    # ------------------------------------------------------------------ infrastruktura

    def close(self) -> None:
        self._conn.close()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Transakcja; zagnieżdżone wywołania należą do zewnętrznej."""
        if self._depth == 0:
            self._conn.execute("BEGIN IMMEDIATE")
        self._depth += 1
        try:
            yield
        except BaseException:
            self._depth -= 1
            if self._depth == 0:
                self._conn.execute("ROLLBACK")
            raise
        self._depth -= 1
        if self._depth == 0:
            self._conn.execute("COMMIT")

    def migrate(self) -> list[str]:
        """Uruchamia brakujące migracje z ``cortex/store/migrations``. Zwraca zastosowane."""
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT)"
        )
        done = {r[0] for r in self._conn.execute("SELECT name FROM schema_migrations")}
        folder = resources.files("cortex.store") / "migrations"
        applied = []
        for item in sorted(folder.iterdir(), key=lambda f: f.name):
            if not item.name.endswith(".sql") or item.name in done:
                continue
            script = item.read_text(encoding="utf-8")
            self._conn.executescript(
                "BEGIN;\n" + script + "\nINSERT INTO schema_migrations VALUES "
                f"('{item.name}', datetime('now'));\nCOMMIT;"
            )
            applied.append(item.name)
        return applied

    def _exec(self, sql: str, params: Sequence[Any] | dict[str, Any] = ()) -> sqlite3.Cursor:
        return self._conn.execute(sql, params)

    @staticmethod
    def _scope_clause(scopes: Sequence[str] | None, column: str = "scope") -> tuple[str, list[str]]:
        if not scopes:
            return "1", []
        parts, params = [], []
        for scope in scopes:
            if scope.endswith(":*"):
                parts.append(f"{column} LIKE ?")
                params.append(scope[:-1] + "%")
            else:
                parts.append(f"{column} = ?")
                params.append(scope)
        return "(" + " OR ".join(parts) + ")", params

    @staticmethod
    def _in(column: str, values: Sequence[str]) -> tuple[str, list[str]]:
        if not values:
            return "1", []
        return f"{column} IN ({','.join('?' * len(values))})", [str(v) for v in values]

    # ------------------------------------------------------------------ źródła

    def put_source(self, source: Source) -> None:
        self._exec(
            "INSERT OR REPLACE INTO sources VALUES (?,?,?,?,?,?,?,?)",
            (
                source.id,
                source.kind,
                source.uri,
                source.title,
                source.excerpt,
                source.content_hash,
                _ts(source.captured_at),
                source.captured_by,
            ),
        )

    def get_source(self, source_id: str) -> Source | None:
        row = self._exec("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
        return Source(**dict(row)) if row else None

    # ------------------------------------------------------------------ encje

    def put_entity(self, entity: Entity) -> None:
        with self.transaction():
            self._exec(
                """INSERT INTO entities VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT (id) DO UPDATE SET type=excluded.type, name=excluded.name,
                  name_norm=excluded.name_norm, summary=excluded.summary, scope=excluded.scope,
                  sensitivity=excluded.sensitivity, status=excluded.status,
                  attributes=excluded.attributes, updated_at=excluded.updated_at,
                  version=excluded.version""",
                (
                    entity.id,
                    entity.type,
                    entity.name,
                    normalize(entity.name),
                    entity.summary,
                    entity.scope,
                    entity.sensitivity,
                    entity.status,
                    json.dumps(entity.attributes, ensure_ascii=False, sort_keys=True),
                    entity.created_by,
                    _ts(entity.created_at),
                    _ts(entity.updated_at),
                    entity.version,
                ),
            )
            self._exec("DELETE FROM entity_aliases WHERE entity_id = ?", (entity.id,))
            for alias in entity.aliases:
                self._exec(
                    "INSERT OR IGNORE INTO entity_aliases VALUES (?,?,?)",
                    (entity.id, alias, normalize(alias)),
                )
            self._index(
                entity.id,
                ObjectType.ENTITY,
                entity.type,
                entity.scope,
                entity.status,
                entity.name,
                " ".join([*entity.aliases, entity.summary or ""]),
            )

    def _entity_from_row(self, row: sqlite3.Row) -> Entity:
        data = dict(row)
        data.pop("name_norm")
        data["attributes"] = json.loads(data["attributes"])
        data["aliases"] = [
            r[0]
            for r in self._exec(
                "SELECT alias FROM entity_aliases WHERE entity_id = ? ORDER BY rowid",
                (data["id"],),
            )
        ]
        return Entity(**data)

    def get_entity(self, entity_id: str) -> Entity | None:
        row = self._exec("SELECT * FROM entities WHERE id = ?", (entity_id,)).fetchone()
        return self._entity_from_row(row) if row else None

    def find_entities(self, name: str, scopes: Sequence[str] | None = None) -> list[Entity]:
        """Encje (nieusunięte) o dokładnie tej nazwie albo aliasie."""
        norm = normalize(name)
        scope_sql, scope_params = self._scope_clause(scopes, "e.scope")
        rows = self._exec(
            f"""SELECT DISTINCT e.* FROM entities e
                LEFT JOIN entity_aliases a ON a.entity_id = e.id
                WHERE (e.name_norm = ? OR a.alias_norm = ?) AND e.status != 'deleted'
                  AND {scope_sql}
                ORDER BY e.id""",
            [norm, norm, *scope_params],
        ).fetchall()
        return [self._entity_from_row(r) for r in rows]

    def list_entities(
        self,
        entity_type: str | None = None,
        scopes: Sequence[str] | None = None,
        statuses: Sequence[Status] = (Status.ACTIVE,),
        limit: int = 100,
    ) -> list[Entity]:
        scope_sql, scope_params = self._scope_clause(scopes)
        status_sql, status_params = self._in("status", statuses)
        type_sql, type_params = self._in("type", [entity_type] if entity_type else [])
        rows = self._exec(
            f"""SELECT * FROM entities WHERE {scope_sql} AND {status_sql} AND {type_sql}
                ORDER BY name_norm LIMIT ?""",
            [*scope_params, *status_params, *type_params, limit],
        ).fetchall()
        return [self._entity_from_row(r) for r in rows]

    # ------------------------------------------------------------------ fakty

    def put_fact(self, fact: Fact) -> None:
        with self.transaction():
            self._exec(
                """INSERT INTO facts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT (id) DO UPDATE SET kind=excluded.kind, content=excluded.content,
                  key=excluded.key,
                  subject_id=excluded.subject_id, scope=excluded.scope,
                  sensitivity=excluded.sensitivity, status=excluded.status,
                  provenance=excluded.provenance, source_id=excluded.source_id,
                  valid_from=excluded.valid_from, valid_to=excluded.valid_to,
                  supersedes_id=excluded.supersedes_id, updated_at=excluded.updated_at,
                  version=excluded.version""",
                (
                    fact.id,
                    fact.kind,
                    fact.content,
                    fact.subject_id,
                    fact.scope,
                    fact.sensitivity,
                    fact.status,
                    fact.provenance,
                    fact.source_id,
                    fact.created_by,
                    _ts(fact.valid_from),
                    _ts(fact.valid_to),
                    fact.supersedes_id,
                    _ts(fact.created_at),
                    _ts(fact.updated_at),
                    fact.version,
                    fact.key,
                ),
            )
            self._exec("DELETE FROM fact_entities WHERE fact_id = ?", (fact.id,))
            for position, entity_id in enumerate(fact.about_ids):
                self._exec(
                    "INSERT OR IGNORE INTO fact_entities VALUES (?,?,?)",
                    (fact.id, entity_id, position),
                )
            self._index(
                fact.id, ObjectType.FACT, fact.kind, fact.scope, fact.status, "", fact.content
            )

    def _fact_from_row(self, row: sqlite3.Row) -> Fact:
        data = dict(row)
        data["about_ids"] = [
            r[0]
            for r in self._exec(
                "SELECT entity_id FROM fact_entities WHERE fact_id = ? ORDER BY position",
                (data["id"],),
            )
        ]
        return Fact(**data)

    def get_fact(self, fact_id: str) -> Fact | None:
        row = self._exec("SELECT * FROM facts WHERE id = ?", (fact_id,)).fetchone()
        return self._fact_from_row(row) if row else None

    def list_facts(
        self,
        entity_id: str | None = None,
        scopes: Sequence[str] | None = None,
        statuses: Sequence[Status] = (Status.ACTIVE,),
        limit: int = 100,
    ) -> list[Fact]:
        scope_sql, scope_params = self._scope_clause(scopes)
        status_sql, status_params = self._in("status", statuses)
        entity_sql, entity_params = "1", []
        if entity_id:
            entity_sql = (
                "(subject_id = ? OR id IN (SELECT fact_id FROM fact_entities WHERE entity_id = ?))"
            )
            entity_params = [entity_id, entity_id]
        rows = self._exec(
            f"""SELECT * FROM facts WHERE {scope_sql} AND {status_sql} AND {entity_sql}
                ORDER BY id LIMIT ?""",
            [*scope_params, *status_params, *entity_params, limit],
        ).fetchall()
        return [self._fact_from_row(r) for r in rows]

    # ------------------------------------------------------------------ relacje

    def put_relation(self, relation: Relation) -> None:
        self._exec(
            """INSERT INTO relations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT (id) DO UPDATE SET type=excluded.type, scope=excluded.scope,
              status=excluded.status, provenance=excluded.provenance,
              source_ref_id=excluded.source_ref_id, valid_from=excluded.valid_from,
              valid_to=excluded.valid_to, updated_at=excluded.updated_at,
              version=excluded.version""",
            (
                relation.id,
                relation.source_id,
                relation.target_id,
                relation.type,
                relation.scope,
                relation.status,
                relation.provenance,
                relation.source_ref_id,
                _ts(relation.valid_from),
                _ts(relation.valid_to),
                relation.created_by,
                _ts(relation.created_at),
                _ts(relation.updated_at),
                relation.version,
            ),
        )

    def get_relation(self, relation_id: str) -> Relation | None:
        row = self._exec("SELECT * FROM relations WHERE id = ?", (relation_id,)).fetchone()
        return Relation(**dict(row)) if row else None

    def list_relations(
        self, entity_id: str, statuses: Sequence[Status] = (Status.ACTIVE,)
    ) -> list[Relation]:
        status_sql, status_params = self._in("status", statuses)
        rows = self._exec(
            f"""SELECT * FROM relations WHERE (source_id = ? OR target_id = ?) AND {status_sql}
                ORDER BY id""",
            [entity_id, entity_id, *status_params],
        ).fetchall()
        return [Relation(**dict(r)) for r in rows]

    # ------------------------------------------------------------------ historia

    def add_revision(self, revision: Revision) -> None:
        self._exec(
            "INSERT INTO revisions VALUES (?,?,?,?,?,?,?,?,?)",
            (
                revision.id,
                revision.object_id,
                revision.object_type,
                revision.version,
                revision.change,
                json.dumps(revision.snapshot, ensure_ascii=False, sort_keys=True)
                if revision.snapshot is not None
                else None,
                revision.actor,
                revision.reason,
                _ts(revision.at),
            ),
        )

    def list_revisions(self, object_id: str) -> list[Revision]:
        rows = self._exec(
            "SELECT * FROM revisions WHERE object_id = ? ORDER BY version", (object_id,)
        ).fetchall()
        return [self._revision_from_row(r) for r in rows]

    @staticmethod
    def _revision_from_row(row: sqlite3.Row) -> Revision:
        data = dict(row)
        data["snapshot"] = json.loads(data["snapshot"]) if data["snapshot"] else None
        return Revision(**data)

    def scrub_revisions(self, object_id: str) -> None:
        """Usuwa treść ze wszystkich rewizji obiektu (twarde usunięcie, D-5)."""
        self._exec("UPDATE revisions SET snapshot = NULL WHERE object_id = ?", (object_id,))

    # ------------------------------------------------------------------ propozycje i konflikty

    def put_proposal(self, proposal: Proposal) -> None:
        self._exec(
            "INSERT OR REPLACE INTO proposals VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                proposal.id,
                proposal.kind,
                proposal.status,
                json.dumps(proposal.payload, ensure_ascii=False, default=str),
                proposal.target_id,
                proposal.reason,
                proposal.source_id,
                proposal.scope,
                json.dumps(proposal.checks, ensure_ascii=False, default=str),
                proposal.created_by,
                _ts(proposal.created_at),
                proposal.decided_by,
                _ts(proposal.decided_at),
                proposal.decision_note,
                proposal.result_id,
            ),
        )

    @staticmethod
    def _proposal_from_row(row: sqlite3.Row) -> Proposal:
        data = dict(row)
        data["payload"] = json.loads(data["payload"])
        data["checks"] = json.loads(data["checks"])
        return Proposal(**data)

    def get_proposal(self, proposal_id: str) -> Proposal | None:
        row = self._exec("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
        return self._proposal_from_row(row) if row else None

    def list_proposals(
        self, statuses: Sequence[ProposalStatus] | None = None, limit: int = 100
    ) -> list[Proposal]:
        status_sql, params = self._in("status", statuses or [])
        rows = self._exec(
            f"SELECT * FROM proposals WHERE {status_sql} ORDER BY created_at, id LIMIT ?",
            [*params, limit],
        ).fetchall()
        return [self._proposal_from_row(r) for r in rows]

    def put_conflict(self, conflict: Conflict) -> None:
        self._exec(
            "INSERT OR REPLACE INTO conflicts VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                conflict.id,
                json.dumps(conflict.fact_ids),
                conflict.reason,
                conflict.status,
                conflict.created_by,
                _ts(conflict.created_at),
                conflict.resolved_by,
                _ts(conflict.resolved_at),
                conflict.resolution,
                conflict.kept_id,
            ),
        )

    @staticmethod
    def _conflict_from_row(row: sqlite3.Row) -> Conflict:
        data = dict(row)
        data["fact_ids"] = json.loads(data["fact_ids"])
        return Conflict(**data)

    def get_conflict(self, conflict_id: str) -> Conflict | None:
        row = self._exec("SELECT * FROM conflicts WHERE id = ?", (conflict_id,)).fetchone()
        return self._conflict_from_row(row) if row else None

    def list_conflicts(
        self,
        statuses: Sequence[ConflictStatus] | None = None,
        fact_id: str | None = None,
        limit: int = 100,
    ) -> list[Conflict]:
        status_sql, params = self._in("status", statuses or [])
        fact_sql: str = "1"
        if fact_id:
            fact_sql = "EXISTS (SELECT 1 FROM json_each(fact_ids) WHERE value = ?)"
            params.append(fact_id)
        rows = self._exec(
            f"""SELECT * FROM conflicts WHERE {status_sql} AND {fact_sql}
                ORDER BY created_at, id LIMIT ?""",
            [*params, limit],
        ).fetchall()
        return [self._conflict_from_row(r) for r in rows]

    # ------------------------------------------------------------------ integracje i audyt

    def put_integration(self, integration: Integration) -> None:
        self._exec(
            "INSERT OR REPLACE INTO integrations VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                integration.id,
                integration.name,
                integration.mode,
                None if integration.scopes is None else json.dumps(integration.scopes),
                json.dumps([str(k) for k in integration.auto_kinds]),
                integration.token_hash,
                integration.token_hint,
                _ts(integration.created_at),
                _ts(integration.last_used_at),
                _ts(integration.revoked_at),
            ),
        )

    @staticmethod
    def _integration_from_row(row: sqlite3.Row) -> Integration:
        data = dict(row)
        data["scopes"] = json.loads(data["scopes"]) if data["scopes"] else None
        data["auto_kinds"] = json.loads(data["auto_kinds"])
        return Integration(**data)

    def get_integration(self, name: str) -> Integration | None:
        row = self._exec("SELECT * FROM integrations WHERE name = ?", (name,)).fetchone()
        return self._integration_from_row(row) if row else None

    def find_integration_by_token_hash(self, token_hash: str) -> Integration | None:
        row = self._exec(
            "SELECT * FROM integrations WHERE token_hash = ?", (token_hash,)
        ).fetchone()
        return self._integration_from_row(row) if row else None

    def list_integrations(self) -> list[Integration]:
        rows = self._exec("SELECT * FROM integrations ORDER BY name").fetchall()
        return [self._integration_from_row(r) for r in rows]

    def add_audit(self, entry: AuditEntry) -> None:
        self._exec(
            "INSERT INTO audit_log VALUES (?,?,?,?,?,?,?,?,?)",
            (
                entry.id,
                _ts(entry.at),
                entry.actor,
                entry.channel,
                entry.operation,
                json.dumps(entry.object_ids),
                None if entry.scopes is None else json.dumps(entry.scopes),
                int(entry.ok),
                entry.detail,
            ),
        )

    def list_audit(
        self, actor: str | None = None, object_id: str | None = None, limit: int = 100
    ) -> list[AuditEntry]:
        where, params = ["1"], []
        if actor:
            where.append("actor = ?")
            params.append(actor)
        if object_id:
            where.append("EXISTS (SELECT 1 FROM json_each(object_ids) WHERE value = ?)")
            params.append(object_id)
        rows = self._exec(
            f"""SELECT * FROM audit_log WHERE {" AND ".join(where)}
                ORDER BY at DESC, id DESC LIMIT ?""",
            [*params, limit],
        ).fetchall()
        result = []
        for row in rows:
            data = dict(row)
            data["object_ids"] = json.loads(data["object_ids"])
            data["scopes"] = json.loads(data["scopes"]) if data["scopes"] else None
            data["ok"] = bool(data["ok"])
            result.append(AuditEntry(**data))
        return result

    # ------------------------------------------------------------------ wektory (dodatek)

    def put_embedding(
        self, object_id: str, model: str, version: int, vector: bytes, dim: int
    ) -> None:
        self._exec(
            """INSERT INTO embeddings (object_id, model, version, dim, vector, updated_at)
               VALUES (?, ?, ?, ?, ?, datetime('now'))
               ON CONFLICT (object_id) DO UPDATE SET model = excluded.model,
                 version = excluded.version, dim = excluded.dim, vector = excluded.vector,
                 updated_at = excluded.updated_at""",
            [object_id, model, version, dim, vector],
        )

    def list_embeddings(self, model: str) -> list[tuple[str, bytes]]:
        rows = self._exec(
            """SELECT e.object_id, e.vector FROM embeddings e JOIN facts f ON f.id = e.object_id
               WHERE e.model = ? AND e.version = f.version
                 AND f.status IN ('active', 'disputed')""",
            [model],
        ).fetchall()
        return [(r["object_id"], r["vector"]) for r in rows]

    def stale_embeddings(self, model: str, limit: int = 10_000) -> list[Fact]:
        """Aktywne fakty bez aktualnego wektora dla modelu."""
        rows = self._exec(
            """SELECT f.* FROM facts f
               LEFT JOIN embeddings e ON e.object_id = f.id AND e.model = ?
               WHERE f.status IN ('active', 'disputed')
                 AND (e.object_id IS NULL OR e.version != f.version)
               LIMIT ?""",
            [model, limit],
        ).fetchall()
        return [self._fact_from_row(r) for r in rows]

    def prune_embeddings(self, model: str | None = None) -> int:
        """Usuwa wektory faktów nieaktywnych i (gdy podano model) innych modeli."""
        cursor = self._exec(
            """DELETE FROM embeddings WHERE object_id IN (
                 SELECT id FROM facts WHERE status NOT IN ('active', 'disputed'))
               OR (? IS NOT NULL AND model != ?)""",
            [model, model],
        )
        return cursor.rowcount

    def delete_embeddings(self, object_id: str | None = None) -> int:
        if object_id is None:
            return self._exec("DELETE FROM embeddings").rowcount
        return self._exec("DELETE FROM embeddings WHERE object_id = ?", [object_id]).rowcount

    def embedding_stats(self) -> dict[str, int]:
        rows = self._exec("SELECT model, COUNT(*) AS n FROM embeddings GROUP BY model").fetchall()
        return {r["model"]: r["n"] for r in rows}

    # ------------------------------------------------------------------ import rozmów

    def get_chat_import(self, key: str) -> dict[str, Any] | None:
        row = self._exec("SELECT * FROM chat_imports WHERE key = ?", [key]).fetchone()
        return dict(row) if row else None

    def put_chat_import(
        self,
        key: str,
        fmt: str,
        title: str | None,
        content_hash: str,
        extractor: str,
        candidates: int,
        proposals: int,
    ) -> None:
        self._exec(
            """INSERT INTO chat_imports
                 (key, format, title, content_hash, extractor, candidates, proposals, imported_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now'))
               ON CONFLICT (key) DO UPDATE SET title = excluded.title,
                 content_hash = excluded.content_hash, extractor = excluded.extractor,
                 candidates = excluded.candidates, proposals = excluded.proposals,
                 imported_at = excluded.imported_at""",
            [key, fmt, title, content_hash, extractor, candidates, proposals],
        )

    # ------------------------------------------------------------------ fakty po kluczu

    def facts_by_key(self, subject_id: str, key: str) -> list[Fact]:
        rows = self._exec(
            """SELECT * FROM facts WHERE subject_id = ? AND key = ?
               AND status IN ('active', 'disputed') ORDER BY created_at""",
            [subject_id, key],
        ).fetchall()
        return [self._fact_from_row(r) for r in rows]

    def facts_created(self, since: str, actor_prefix: str | None = None) -> list[Fact]:
        """Fakty utworzone od ``since`` (ISO), opcjonalnie przez aktorów z prefiksem."""
        rows = self._exec(
            """SELECT * FROM facts WHERE created_at >= ?
               AND (? IS NULL OR created_by LIKE ? || '%')
               ORDER BY created_at DESC LIMIT 500""",
            [since, actor_prefix, actor_prefix],
        ).fetchall()
        return [self._fact_from_row(r) for r in rows]

    # ------------------------------------------------------------------ przechwytywanie

    def add_capture(self, row: dict[str, Any]) -> None:
        columns = ", ".join(row)
        self._exec(
            f"INSERT INTO captures ({columns}) VALUES ({','.join('?' * len(row))})",
            list(row.values()),
        )

    def claim_capture(self, now: str, stale_before: str) -> dict[str, Any] | None:
        """Bierze najstarszy oczekujący wpis (albo porzucony przez inny proces) do pracy."""
        with self.transaction():
            row = self._exec(
                """SELECT * FROM captures WHERE status = 'pending'
                   OR (status = 'working' AND claimed_at < ?)
                   ORDER BY received_at LIMIT 1""",
                [stale_before],
            ).fetchone()
            if row is None:
                return None
            self._exec(
                """UPDATE captures SET status = 'working', claimed_at = ?,
                   attempts = attempts + 1 WHERE id = ?""",
                [now, row["id"]],
            )
        return dict(row)

    def finish_capture(
        self,
        capture_id: str,
        status: str,
        reason: str | None = None,
        extractor: str | None = None,
        result: dict[str, Any] | None = None,
        keep_text: bool = False,
    ) -> None:
        self._exec(
            """UPDATE captures SET status = ?, reason = ?, extractor = ?, result = ?,
                 processed_at = datetime('now'),
                 text = CASE WHEN ? THEN text ELSE NULL END
               WHERE id = ?""",
            [
                status,
                reason,
                extractor,
                json.dumps(result, ensure_ascii=False) if result is not None else None,
                keep_text,
                capture_id,
            ],
        )

    def list_captures(
        self, since: str | None = None, statuses: Sequence[str] = (), limit: int = 100
    ) -> list[dict[str, Any]]:
        status_sql, status_params = self._in("status", statuses)
        rows = self._exec(
            f"""SELECT * FROM captures WHERE {status_sql}
                AND (? IS NULL OR received_at >= ?)
                ORDER BY received_at DESC LIMIT ?""",
            [*status_params, since, since, limit],
        ).fetchall()
        result = []
        for r in rows:
            item = dict(r)
            item["result"] = json.loads(item["result"]) if item["result"] else {}
            result.append(item)
        return result

    def prune_captures(self, before: str) -> int:
        return self._exec(
            "DELETE FROM captures WHERE status NOT IN ('pending', 'working') AND received_at < ?",
            [before],
        ).rowcount

    # ------------------------------------------------------------------ ustawienia

    def get_setting(self, key: str) -> Any:
        row = self._exec("SELECT value FROM settings WHERE key = ?", [key]).fetchone()
        return json.loads(row["value"]) if row else None

    def set_setting(self, key: str, value: Any) -> None:
        if value is None:
            self._exec("DELETE FROM settings WHERE key = ?", [key])
            return
        self._exec(
            """INSERT INTO settings (key, value) VALUES (?, ?)
               ON CONFLICT (key) DO UPDATE SET value = excluded.value""",
            [key, json.dumps(value, ensure_ascii=False)],
        )

    def backup(self, target: str | Path) -> None:
        """Spójna kopia bazy w trakcie pracy (SQLite online backup API)."""
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        destination = sqlite3.connect(str(target))
        try:
            self._conn.backup(destination)
        finally:
            destination.close()

    # ------------------------------------------------------------------ wyszukiwanie

    def _index(
        self,
        object_id: str,
        object_type: ObjectType,
        subtype: str,
        scope: str,
        status: Status,
        title: str,
        body: str,
    ) -> None:
        self._exec("DELETE FROM search_fts WHERE object_id = ?", (object_id,))
        if status == Status.DELETED:
            return
        self._exec(
            "INSERT INTO search_fts VALUES (?,?,?,?,?,?,?)",
            (object_id, object_type, subtype, scope, status, title, body),
        )

    @staticmethod
    def _fts_query(query: str, operator: str) -> str:
        tokens = _TOKEN.findall(query)
        return f" {operator} ".join(f'"{t}"*' for t in tokens)

    def search(self, query: str, filters: SearchFilters | None = None) -> list[SearchHit]:
        """Wyszukiwanie bm25: najpierw wszystkie słowa (AND), a gdy brak wyników, dowolne (OR)."""
        f = filters or SearchFilters()
        if not _TOKEN.search(query):
            return []
        scope_sql, scope_params = self._scope_clause(f.scopes)
        status_sql, status_params = self._in("status", f.statuses)
        type_sql, type_params = self._in("object_type", f.object_types or [])
        sub_sql, sub_params = self._in("subtype", f.subtypes or [])
        sql = f"""SELECT object_id, object_type, subtype, scope, status, title,
                    snippet(search_fts, -1, '[', ']', '…', 12) AS snip,
                    bm25(search_fts, 0, 0, 0, 0, 0, 3.0, 1.0) AS score
                  FROM search_fts
                  WHERE search_fts MATCH ? AND {scope_sql} AND {status_sql}
                    AND {type_sql} AND {sub_sql}
                  ORDER BY score LIMIT ?"""
        for operator in ("AND", "OR"):
            rows = self._exec(
                sql,
                [
                    self._fts_query(query, operator),
                    *scope_params,
                    *status_params,
                    *type_params,
                    *sub_params,
                    f.limit,
                ],
            ).fetchall()
            if rows:
                return [
                    SearchHit(
                        object_id=r["object_id"],
                        object_type=ObjectType(r["object_type"]),
                        subtype=r["subtype"],
                        scope=r["scope"],
                        status=Status(r["status"]),
                        title=r["title"],
                        snippet=r["snip"],
                        score=-float(r["score"]),
                    )
                    for r in rows
                ]
        return []

    def related(
        self,
        entity_id: str,
        relation_types: Sequence[str] | None = None,
        depth: int = 1,
    ) -> list[RelatedItem]:
        """Encje osiągalne aktywnymi relacjami (w obu kierunkach) do ``depth`` skoków."""
        depth = max(1, min(depth, MAX_DEPTH))
        types = list(relation_types or [])
        params: dict[str, Any] = {"start": entity_id, "depth": depth}
        params.update({f"t{i}": t for i, t in enumerate(types)})
        type_sql = f"type IN ({','.join(f':t{i}' for i in range(len(types)))})" if types else "1"
        rows = self._exec(
            f"""WITH RECURSIVE
                edges(rel_id, a, b, type, direction) AS (
                    SELECT id, source_id, target_id, type, 'out' FROM relations
                      WHERE status = 'active' AND {type_sql}
                    UNION ALL
                    SELECT id, target_id, source_id, type, 'in' FROM relations
                      WHERE status = 'active' AND {type_sql}
                ),
                walk(entity_id, parent_id, depth, rel_id, type, direction, path) AS (
                    SELECT b, a, 1, rel_id, type, direction, ',' || :start || ',' || b || ','
                      FROM edges WHERE a = :start
                    UNION ALL
                    SELECT e.b, e.a, w.depth + 1, e.rel_id, e.type, e.direction,
                           w.path || e.b || ','
                      FROM walk w JOIN edges e ON e.a = w.entity_id
                      WHERE w.depth < :depth AND instr(w.path, ',' || e.b || ',') = 0
                )
                SELECT entity_id, parent_id, MIN(depth) AS depth, rel_id, type, direction
                FROM walk WHERE entity_id != :start
                GROUP BY entity_id ORDER BY depth, entity_id""",
            params,
        ).fetchall()
        return [
            RelatedItem(
                entity_id=r["entity_id"],
                parent_id=r["parent_id"],
                depth=r["depth"],
                via_relation_id=r["rel_id"],
                relation_type=r["type"],
                direction=r["direction"],
            )
            for r in rows
        ]

    # ------------------------------------------------------------------ eksport / import

    def is_empty(self) -> bool:
        for table in (
            "sources",
            "entities",
            "facts",
            "relations",
            "revisions",
            "proposals",
            "conflicts",
        ):
            if self._exec(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                return False
        return True

    def dump(self) -> Snapshot:
        return Snapshot(
            sources=[Source(**dict(r)) for r in self._exec("SELECT * FROM sources ORDER BY id")],
            entities=[
                self._entity_from_row(r) for r in self._exec("SELECT * FROM entities ORDER BY id")
            ],
            facts=[self._fact_from_row(r) for r in self._exec("SELECT * FROM facts ORDER BY id")],
            relations=[
                Relation(**dict(r)) for r in self._exec("SELECT * FROM relations ORDER BY id")
            ],
            revisions=[
                self._revision_from_row(r)
                for r in self._exec("SELECT * FROM revisions ORDER BY object_id, version")
            ],
            proposals=[
                self._proposal_from_row(r)
                for r in self._exec("SELECT * FROM proposals ORDER BY id")
            ],
            conflicts=[
                self._conflict_from_row(r)
                for r in self._exec("SELECT * FROM conflicts ORDER BY id")
            ],
        )

    def load(self, snapshot: Snapshot) -> None:
        with self.transaction():
            self._exec("PRAGMA defer_foreign_keys = ON")
            for source in snapshot.sources:
                self.put_source(source)
            for entity in snapshot.entities:
                self.put_entity(entity)
            for fact in snapshot.facts:
                self.put_fact(fact)
            for relation in snapshot.relations:
                self.put_relation(relation)
            for revision in snapshot.revisions:
                self.add_revision(revision)
            for proposal in snapshot.proposals:
                self.put_proposal(proposal)
            for conflict in snapshot.conflicts:
                self.put_conflict(conflict)
