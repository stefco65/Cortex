-- Cortex: schemat początkowy (ARCHITECTURE.md §3.5)

CREATE TABLE sources (
    id           TEXT PRIMARY KEY,
    kind         TEXT NOT NULL,
    uri          TEXT,
    title        TEXT,
    excerpt      TEXT,
    content_hash TEXT,
    captured_at  TEXT NOT NULL,
    captured_by  TEXT NOT NULL
);

CREATE TABLE entities (
    id          TEXT PRIMARY KEY,
    type        TEXT NOT NULL,
    name        TEXT NOT NULL,
    name_norm   TEXT NOT NULL,
    summary     TEXT,
    scope       TEXT NOT NULL,
    sensitivity TEXT NOT NULL,
    status      TEXT NOT NULL,
    attributes  TEXT NOT NULL DEFAULT '{}',
    created_by  TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    version     INTEGER NOT NULL
);
-- Ta sama nazwa nie może się powtórzyć w jednym zakresie (pomijając usunięte).
CREATE UNIQUE INDEX entities_scope_name ON entities (scope, name_norm) WHERE status != 'deleted';
CREATE INDEX entities_type ON entities (type);

CREATE TABLE entity_aliases (
    entity_id  TEXT NOT NULL REFERENCES entities (id) ON DELETE CASCADE,
    alias      TEXT NOT NULL,
    alias_norm TEXT NOT NULL,
    PRIMARY KEY (entity_id, alias_norm)
);
CREATE INDEX entity_aliases_norm ON entity_aliases (alias_norm);

CREATE TABLE facts (
    id            TEXT PRIMARY KEY,
    kind          TEXT NOT NULL,
    content       TEXT NOT NULL,
    subject_id    TEXT NOT NULL REFERENCES entities (id),
    scope         TEXT NOT NULL,
    sensitivity   TEXT NOT NULL,
    status        TEXT NOT NULL,
    provenance    TEXT NOT NULL,
    source_id     TEXT REFERENCES sources (id),
    created_by    TEXT NOT NULL,
    valid_from    TEXT,
    valid_to      TEXT,
    supersedes_id TEXT REFERENCES facts (id),
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    version       INTEGER NOT NULL
);
CREATE INDEX facts_subject ON facts (subject_id, status);

CREATE TABLE fact_entities (
    fact_id   TEXT NOT NULL REFERENCES facts (id) ON DELETE CASCADE,
    entity_id TEXT NOT NULL REFERENCES entities (id),
    position  INTEGER NOT NULL,
    PRIMARY KEY (fact_id, entity_id)
);
CREATE INDEX fact_entities_entity ON fact_entities (entity_id);

CREATE TABLE relations (
    id            TEXT PRIMARY KEY,
    source_id     TEXT NOT NULL REFERENCES entities (id),
    target_id     TEXT NOT NULL REFERENCES entities (id),
    type          TEXT NOT NULL,
    scope         TEXT NOT NULL,
    status        TEXT NOT NULL,
    provenance    TEXT NOT NULL,
    source_ref_id TEXT REFERENCES sources (id),
    valid_from    TEXT,
    valid_to      TEXT,
    created_by    TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    version       INTEGER NOT NULL
);
CREATE INDEX relations_source ON relations (source_id, status);
CREATE INDEX relations_target ON relations (target_id, status);

CREATE TABLE revisions (
    id          TEXT PRIMARY KEY,
    object_id   TEXT NOT NULL,
    object_type TEXT NOT NULL,
    version     INTEGER NOT NULL,
    change      TEXT NOT NULL,
    snapshot    TEXT,
    actor       TEXT NOT NULL,
    reason      TEXT,
    at          TEXT NOT NULL,
    UNIQUE (object_id, version)
);

-- Indeks pełnotekstowy encji i faktów; kolumny UNINDEXED służą do filtrowania.
CREATE VIRTUAL TABLE search_fts USING fts5 (
    object_id UNINDEXED,
    object_type UNINDEXED,
    subtype UNINDEXED,
    scope UNINDEXED,
    status UNINDEXED,
    title,
    body,
    tokenize = 'unicode61 remove_diacritics 2'
);
