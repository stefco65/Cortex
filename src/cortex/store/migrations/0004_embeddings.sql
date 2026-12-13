-- Cortex: wektory faktów do deduplikacji semantycznej (opcjonalny dodatek)
-- Wektor (float32, znormalizowany) liczony z treści faktu w danej wersji.
-- Fakty usunięte lub nieaktywne nie mają wektorów.

CREATE TABLE embeddings (
    object_id  TEXT PRIMARY KEY REFERENCES facts (id),
    model      TEXT NOT NULL,
    version    INTEGER NOT NULL,
    dim        INTEGER NOT NULL,
    vector     BLOB NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX embeddings_model ON embeddings (model);
