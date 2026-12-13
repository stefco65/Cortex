-- Cortex: wyodrębnianie wiedzy w locie (ADR 0009).

-- Klucz atrybutu faktu, np. "body.height": pozwala wykryć zmianę wartości (190 -> 195 cm).
ALTER TABLE facts ADD COLUMN key TEXT;
CREATE INDEX facts_key ON facts (subject_id, key) WHERE key IS NOT NULL;

-- Kolejka i rejestr przechwyconych wypowiedzi. Treść (już bez sekretów) leży tu tylko do
-- przetworzenia; potem zostaje sam wynik, bez tekstu.
CREATE TABLE captures (
    id           TEXT PRIMARY KEY,
    received_at  TEXT NOT NULL,
    client       TEXT NOT NULL,
    session_id   TEXT,
    cwd          TEXT,
    text         TEXT,
    status       TEXT NOT NULL,          -- pending | working | done | skipped | error
    reason       TEXT,
    attempts     INTEGER NOT NULL DEFAULT 0,
    claimed_at   TEXT,
    processed_at TEXT,
    extractor    TEXT,
    result       TEXT                    -- JSON: liczniki i id faktów/propozycji
);
CREATE INDEX captures_status ON captures (status, received_at);

-- Proste ustawienia zmieniane z CLI (np. włączenie przechwytywania).
CREATE TABLE settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
