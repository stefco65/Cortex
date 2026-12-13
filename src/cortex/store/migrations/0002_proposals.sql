-- Cortex: propozycje zmian od agentów i zgłoszone konflikty (etap 3)

CREATE TABLE proposals (
    id            TEXT PRIMARY KEY,
    kind          TEXT NOT NULL,
    status        TEXT NOT NULL,
    payload       TEXT NOT NULL,
    target_id     TEXT,
    reason        TEXT,
    source_id     TEXT REFERENCES sources (id),
    scope         TEXT NOT NULL,
    checks        TEXT NOT NULL DEFAULT '{}',
    created_by    TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    decided_by    TEXT,
    decided_at    TEXT,
    decision_note TEXT,
    result_id     TEXT
);
CREATE INDEX proposals_status ON proposals (status, created_at);

CREATE TABLE conflicts (
    id          TEXT PRIMARY KEY,
    fact_ids    TEXT NOT NULL,
    reason      TEXT NOT NULL,
    status      TEXT NOT NULL,
    created_by  TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    resolved_by TEXT,
    resolved_at TEXT,
    resolution  TEXT,
    kept_id     TEXT
);
CREATE INDEX conflicts_status ON conflicts (status, created_at);
