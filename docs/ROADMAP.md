# Roadmapa Cortex

Każdy etap kończy się czymś używalnym. Etap 1 jest rozpisany na zadania; kolejne doprecyzujemy po jego zakończeniu.

| Etap | Cel | Wynik |
|---|---|---|
| **1. Fundament** ✅ | Model danych, magazyn, historia, CLI | Pamięć da się wypełnić i przeszukać z terminala |
| **2. MCP tylko do odczytu** ✅ | `get_context` z budżetem tokenów, `search_memory`, `get_entity` | Claude, Codex i Gemini czytają pamięć lokalnie przez stdio |
| **3. Zapis przez propozycje** ✅ | `remember`, `update_fact`, kolejka akceptacji, deduplikacja, konflikty, embeddingi | Agenci rozwijają pamięć pod kontrolą użytkownika |
| 4. Panel | Propozycje, konflikty, podgląd kontekstu, potem eksplorator grafu | Kontrola pamięci bez terminala |
| **5. Bezpieczeństwo i zdalny serwer** ✅ | Tokeny per integracja, zakresy, `secret_ref`, audyt, Streamable HTTP, Docker | Cortex działa na serwerze zdalnym |
| **6. Automatyzacja** ✅ | Hooki klientów (start/koniec sesji), instrukcje integracyjne, import historii | Pamięć używana i uzupełniana bez ręcznego wywoływania |

## Etap 1: Fundament

**Cel:** stabilny model danych i magazyn, na których zbudujemy wszystko dalej, plus CLI do ręcznej pracy i testów.
**Poza zakresem:** MCP, embeddingi, LLM, uprawnienia, panel.

**Kryteria ukończenia etapu:**
- da się dodać encje, fakty, relacje i źródła z CLI i odczytać je z pełną historią zmian;
- zastąpienie i korekta faktu działają zgodnie z ARCHITECTURE §3.3;
- wyszukiwanie pełnotekstowe z filtrami po zakresie, typie i statusie;
- eksport i import JSONL odtwarza identyczny stan;
- testy pokrywają rdzeń, CI jest zielone.

### Zadania

| # | Zadanie | Szczegóły | Zależy od | Stan |
|---|---|---|---|---|
| 1.1 | Akceptacja decyzji D-0…D-7 | Przegląd ARCHITECTURE §8, poprawki w dokumentach | – | ✅ |
| 1.2 | Szkielet projektu | `uv`, `pyproject.toml`, `src/cortex`, ruff, mypy, pytest, pre-commit | 1.1 (D-0) | ✅ |
| 1.3 | CI | GitHub Actions: lint, typy, testy na Python 3.12 i 3.13 | 1.2 | ⏳ wymaga uruchomienia CI na GitHubie |
| 1.4 | Modele domenowe | Pydantic: `Entity`, `Fact`, `Relation`, `Source`, `Revision`, enumy (`Scope`, `Status`, `Provenance`, `Sensitivity`, `FactKind`, typy encji i relacji); generator ULID z prefiksem | 1.2 | ✅ |
| 1.5 | Schemat i migracje SQLite | Pliki `migrations/0001_init.sql`, runner migracji, WAL, klucze obce, indeksy; FTS5 z tokenizerem `unicode61 remove_diacritics 2` | 1.4 | ✅ |
| 1.6 | Warstwa repozytorium | Interfejs `MemoryStore` (protokół) + implementacja `SqliteStore`; transakcje; aktualizacja FTS w tej samej transakcji | 1.5 | ✅ |
| 1.7 | Historia wersji | Każdy zapis tworzy `Revision` ze snapshotem; operacje `update`, `correct`, `supersede`, `archive`, `restore`, `delete` (tombstone + czyszczenie FTS) | 1.6 | ✅ |
| 1.8 | Usługi rdzenia | `EntityService`, `FactService`, `RelationService`, `SourceService`: walidacja, rozpoznawanie encji po nazwie/aliasie, blokada duplikatów nazw w zakresie | 1.7 | ✅ |
| 1.9 | Wyszukiwanie | FTS z rankingiem bm25, filtry `scope[]`, `type`, `kind`, `status`; dopasowanie po aliasach; `get_related(id, types, depth≤3)` przez rekurencyjne CTE | 1.6 | ✅ |
| 1.10 | CLI | `cortex init`, `entity add/show/list/edit`, `fact add/show/supersede/correct/archive/delete`, `relate`, `source add`, `search`, `history <id>`; wyjście tekstowe i `--json` | 1.8, 1.9 | ✅ |
| 1.11 | Eksport / import | JSONL (jeden obiekt na linię, z rewizjami), wersja formatu w nagłówku; test „eksport → import → identyczny stan” | 1.7 | ✅ |
| 1.12 | Konfiguracja | Ścieżka bazy (`CORTEX_DB`, domyślnie `~/.cortex/cortex.db`), plik `config.toml` ze słownikami typów | 1.2 | ✅ |
| 1.13 | Dane startowe | Skrypt/seed z przykładowym profilem, 2 projektami, zasobem i decyzją (fikcyjne), używany w testach i demo | 1.10 | ✅ |
| 1.14 | Dokumentacja etapu | Aktualizacja README (użycie CLI), opis formatu JSONL, ADR dla decyzji podjętych w trakcie | 1.10, 1.11 | ✅ |

**Realizacja:** wszystkie zadania w PR „Etap 1: fundament”. Odstępstwa od planu: pre-commit pominięty (wystarczy CI), kolumna `name_norm` i częściowy indeks unikalności nazw w zakresie dodane do schematu.

**Kolejność:** 1.1 → 1.2 → 1.3 + 1.4 → 1.5 → 1.6 → 1.7 + 1.9 → 1.8 → 1.10 + 1.11 + 1.12 → 1.13 → 1.14.

### Ryzyka etapu 1

- **Zbyt sztywny słownik typów** utrudni pracę agentom w etapie 3. Łagodzenie: słowniki w konfiguracji, typy własne z prefiksem `x:`.
- **Granularność faktów** (za drobne lub za duże). Łagodzenie: zasada „fakt rozumiany bez kontekstu”, przykłady w seedzie, przegląd na danych Kacpra przed etapem 2.
- **Wydajność FTS przy polskich odmianach.** Łagodzenie: test na realnych danych; w razie potrzeby trigramy lub wcześniejsze embeddingi.

## Etapy 2–6 (zarys)

**Etap 2** ✅. Serwer MCP (`cortex mcp`, stdio i lokalnie Streamable HTTP), `ContextBuilder` z rankingiem i budżetem tokenów (heurystyka zamiast tiktoken, patrz [ADR 0002](adr/0002-mcp-read-only.md)), tryb orientacyjny i zadaniowy, poziomy szczegółowości `brief/normal/full`, narzędzia `get_context`, `search_memory`, `get_entity`, `get_related`, ograniczanie zakresów per serwer (`-s`), podgląd `cortex context`, instrukcje dla Claude Code/Desktop, Codex i Gemini CLI ([INTEGRATIONS](INTEGRATIONS.md)). Do zrobienia ręcznie: próba na każdym z trzech klientów.

**Etap 3** ✅. Narzędzia MCP `remember`, `update_fact`, `relate`, `report_conflict`; kolejka propozycji (`cortex proposal`, interaktywne `cortex review`), deduplikacja dokładna i leksykalna, wykrywanie możliwych sprzeczności, konflikty (`cortex conflict`), oznaczanie konfliktów w kontekście, blokada sekretów. Odstępstwa ([ADR 0003](adr/0003-proposals.md)): propozycje w osobnej tabeli, `report_task_outcome` zastąpione przez `remember`, deduplikacja semantyczna (sqlite-vec + lokalny model) odłożona do decyzji o zależności od modelu.

**Etap 4** ✅. Panel webowy `cortex ui` (Starlette + Jinja + HTMX, graf na canvas z d3-force, bez kroku budowania): wyszukiwarka z filtrami, szczegóły encji i faktów z historią i edycją/korektą/zastąpieniem, graf całej pamięci i otoczenia encji (1–3 kroki), podgląd kontekstu z budżetem (również jako wybrana integracja), kolejka propozycji, konflikty, integracje z tokenami i audyt. Tylko localhost, klucz właściciela albo token integracji (tylko odczyt), CSRF, CSP, audyt zmian. Szczegóły: [ADR 0006](adr/0006-panel.md).

**Etap 5** ✅. Integracje z tokenami (`cortex integration`), tryby `read`/`propose`/`write` z wąską auto-akceptacją, zakresy per integracja (te same reguły dla stdio i HTTP), Streamable HTTP wymagający tokenu, ochrona przed DNS rebinding, audyt bez treści (`cortex audit`), walidacja `secret_ref`, Docker + Caddy z TLS, `cortex backup`. Szczegóły: [DEPLOYMENT](DEPLOYMENT.md), [ADR 0004](adr/0004-security.md).

**Etap 6** ✅. `cortex hook` (start sesji z rozpoznaniem projektu po katalogu, trafny kontekst przy poleceniu, raz na sesję prośba o zapis ustaleń) dla Claude Code, Codex CLI i Gemini CLI; `cortex setup` (MCP, hooki, blok instrukcji w `CLAUDE.md`/`AGENTS.md`/`GEMINI.md`, `--remove`); `cortex import-notes` (notatki jako propozycje). Import historii rozmów z ekstrakcją modelem odłożony ([ADR 0005](adr/0005-hooks.md)).

**Deduplikacja semantyczna** ✅ (opcjonalny dodatek): lokalny wielojęzyczny model ONNX przez fastembed, wektory w SQLite, `cortex semantic index|status|off`, parafrazy wykrywane jako duplikaty i możliwe sprzeczności. Szczegóły: [ADR 0007](adr/0007-semantic-dedup.md).

**Import historii rozmów** ✅: `cortex import-chats` dla eksportów ChatGPT i Claude.ai oraz sesji Claude Code, Codex i Gemini CLI (`--local`). Ekstraktor regułowy działa offline, opcjonalny ekstraktor Claude korzysta z Anthropic API. Wszystko trafia do kolejki propozycji. Szczegóły: [ADR 0008](adr/0008-chat-import.md).

**Wiedza w locie** ✅: hook polecenia, `cortex ingest` i `POST /ingest` wrzucają wypowiedzi do kolejki; prefiltr bez modelu, ekstraktor (Claude Haiku 5.5, Ollama albo reguły) ze schematem kategoria/cecha/wartość/pewność, klucz cechy faktu i wykrywanie zmian wartości, automatyczny zapis bezpiecznych faktów, reszta do propozycji, widok „Dziś” w panelu. Szczegóły: [ADR 0009](adr/0009-live-capture.md).

**Dalej:** próba na żywych klientach, wyszukiwanie hybrydowe (FTS + wektory).
