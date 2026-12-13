-- Cortex: integracje z tokenami i dziennik audytu (etap 5)

CREATE TABLE integrations (
    id           TEXT PRIMARY KEY,
    name         TEXT NOT NULL UNIQUE,
    mode         TEXT NOT NULL,
    scopes       TEXT,
    auto_kinds   TEXT NOT NULL DEFAULT '[]',
    token_hash   TEXT NOT NULL UNIQUE,
    token_hint   TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    last_used_at TEXT,
    revoked_at   TEXT
);

CREATE TABLE audit_log (
    id         TEXT PRIMARY KEY,
    at         TEXT NOT NULL,
    actor      TEXT NOT NULL,
    channel    TEXT NOT NULL,
    operation  TEXT NOT NULL,
    object_ids TEXT NOT NULL DEFAULT '[]',
    scopes     TEXT,
    ok         INTEGER NOT NULL,
    detail     TEXT
);
CREATE INDEX audit_log_at ON audit_log (at);
CREATE INDEX audit_log_actor ON audit_log (actor, at);
