-- Cortex: rejestr zaimportowanych rozmów (bez treści), żeby ponowny import nic nie dublował.

CREATE TABLE chat_imports (
    key          TEXT PRIMARY KEY,
    format       TEXT NOT NULL,
    title        TEXT,
    content_hash TEXT NOT NULL,
    extractor    TEXT NOT NULL,
    candidates   INTEGER NOT NULL DEFAULT 0,
    proposals    INTEGER NOT NULL DEFAULT 0,
    imported_at  TEXT NOT NULL
);
