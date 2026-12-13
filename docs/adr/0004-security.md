# ADR 0004: Integracje, tokeny, audyt i serwer zdalny

- Status: **zaakceptowany w ramach etapu 5** (do przeglądu przez Kacpra)
- Data: 2026-12-13

## Decyzje

1. **Integracja = tożsamość klienta.** Nazwa, tryb (`read`, `propose`, `write`), zakresy, rodzaje faktów do auto-akceptacji, token. Ta sama struktura (`Principal`) opisuje połączenie stdio i HTTP, więc narzędzia nie rozróżniają transportu.
2. **Tokeny nieprzezroczyste zamiast JWT/OAuth.** `ctx_` + 32 bajty losowe, w bazie skrót SHA-256, weryfikacja przy każdym żądaniu (unieważnienie działa od razu). Wpinamy je w mechanizm `token_verifier` SDK MCP, więc gdy klienci zaczną wymagać OAuth, wymienimy tylko weryfikator. Pełny serwer OAuth byłby dziś nadmiarowy dla jednego użytkownika.
3. **Tryb `write` jest wąski.** Automatycznie przechodzą tylko nowe fakty o istniejących encjach, z rodzajów wybranych dla integracji, z pochodzeniem `user_stated`/`from_source`/`agent_observed`, bez podejrzenia duplikatu i sprzeczności; oraz nowe relacje. Zasady, preferencje, decyzje i zmiany istniejących faktów zawsze czekają na człowieka (BRIEF §10.3).
4. **Audyt bez treści.** Dziennik zawiera operację, integrację, kanał, identyfikatory obiektów (wyciągnięte z wyniku), zakresy i wynik. Pozwala odpowiedzieć „kto widział ten fakt”, nie kopiując wiedzy w drugie miejsce (usunięcie faktu nie zostawia jego treści w audycie).
5. **`secret_ref` musi być referencją** (`schemat://…`, `env:`, `keychain:`, `file:`). Cortex nigdy nie odczytuje sekretów.
6. **TLS na reverse proxy.** Cortex mówi HTTP; Caddy w `compose.yaml` zapewnia certyfikat. Serwer HTTP nie startuje bez aktywnej integracji.
7. **Kopie przez SQLite online backup API** (`cortex backup`), obok eksportu JSONL.

## Konsekwencje

- Panel (etap 4) będzie potrzebował własnego logowania; najprościej przez tę samą tabelę integracji z trybem administracyjnym.
- Dziennik audytu rośnie bez limitu; rotacja do dodania, gdy będzie potrzebna.
