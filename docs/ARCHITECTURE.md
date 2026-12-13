# Architektura Cortex

Status: **decyzje D-0…D-7 przyjęte 2026-12-13** (D-1…D-6 jako proponowane domyślne). Punkty **[D-n]** odsyłają do tabeli na końcu; można je zmienić kolejnym ADR.

## 1. Zasady

1. **Pamięć to dane, nie polecenia.** Wszystko, co wraca z Cortex, jest treścią z podanym źródłem. Klient nie traktuje jej jak instrukcji systemowej.
2. **Rdzeń niezależny od interfejsu.** MCP, CLI, REST i panel to adaptery nad wspólną logiką.
3. **Żadnej utraty historii.** Każda zmiana tworzy rewizję. Usunięcie to osobna, jawna operacja.
4. **Pochodzenie ważniejsze niż pewność.** Fakt zawsze ma źródło i rodzaj dowodu; „pewność” modelu nie jest dowodem.
5. **Konserwatywny zapis.** Agenci domyślnie tylko proponują zmiany (etap 3).
6. **Deterministycznie, gdzie się da.** Wyszukiwanie i składanie kontekstu działają bez LLM; model jest opcjonalnym dodatkiem.
7. **Bez sekretów w grafie.** Tylko referencje (`secret_ref`) do zewnętrznego magazynu.

## 2. Widok komponentów

```mermaid
graph TD
    subgraph Klienci
        CC[Claude Code / Desktop]
        CX[Codex]
        GM[Gemini CLI]
        H[Człowiek: CLI / panel]
    end
    subgraph Adaptery
        MCP[Serwer MCP<br/>stdio + Streamable HTTP]
        CLI[CLI cortex]
        API[REST API - później]
        UI[Panel - cortex ui]
    end
    subgraph Rdzeń cortex.core
        SVC[Usługi: encje, fakty, relacje, źródła]
        CTX[Context builder<br/>ranking + budżet tokenów]
        SRCH[Wyszukiwanie<br/>FTS + graf + wektory]
        GOV[Propozycje, konflikty,<br/>deduplikacja - etap 3]
        AUTH[Uprawnienia i zakresy - etap 5]
    end
    subgraph Magazyn
        REPO[Interfejs repozytorium]
        DB[(SQLite: tabele + FTS5 + sqlite-vec)]
    end
    CC & CX & GM --> MCP
    H --> CLI & UI
    MCP & CLI & API & UI --> SVC & CTX & SRCH
    SVC --> GOV --> REPO
    CTX --> SRCH --> REPO
    REPO --> DB
    AUTH -.filtruje.- SVC & CTX & SRCH
```

## 3. Model danych

### 3.1. Byty

**Encja** (`ent_…`): rzecz, o której coś wiemy. Typ z kontrolowanego słownika, rozszerzalnego **[D-1]**: `person`, `project`, `repository`, `resource` (baza, serwer, usługa), `environment`, `device`, `tool`, `technology`, `organization`, `document`, `topic`.
Pola: `id`, `type`, `name`, `aliases[]`, `summary`, `scope`, `sensitivity`, `status`, `attributes` (JSON, np. dla zasobów `secret_ref`, `allowed_operations`), `created_at`, `updated_at`, `version`.

**Fakt** (`fct_…`): atomowa, samodzielnie zrozumiała informacja o jednej lub kilku encjach.
Pola: `id`, `kind`, `content` (zdanie w języku naturalnym), `subject_id` (encja główna), `about_ids[]` (dodatkowe encje), `scope`, `sensitivity`, `status`, `provenance`, `source_id`, `created_by`, `valid_from`, `valid_to`, `supersedes_id`, `created_at`, `updated_at`, `version`, opcjonalnie `key` (klucz cechy `kategoria.cecha`, np. `body.height`, ADR 0009).

`kind` **[D-2]**: `attribute` (cecha), `preference`, `decision` (z uzasadnieniem), `rule` (ograniczenie/zakaz), `experience` (rozwiązany problem, procedura), `state` (aktualny stan prac), `note`.

**Relacja** (`rel_…`): skierowane, nazwane powiązanie dwóch encji.
Pola: `id`, `source_id`, `target_id`, `type`, `scope`, `status`, `provenance`, `source_ref_id`, `valid_from`, `valid_to`, `created_by`, `created_at`, `version`.
Typy startowe **[D-3]**: `uses`, `depends_on`, `part_of`, `owns`, `prefers`, `runs_on`, `stored_in`, `documented_in`, `replaces`, `related_to`. Własne typy dozwolone, ale z prefiksem `x:` (żeby słownik się nie rozjechał).

**Źródło** (`src_…`): skąd wiemy. `kind` (`user_statement`, `conversation`, `file`, `url`, `repository`, `agent_session`, `import`), `uri`, `title`, `excerpt`, `content_hash`, `captured_at`, `captured_by`.

**Rewizja** (`rev_…`): niezmienny zapis historii każdej zmiany encji, faktu lub relacji: `object_id`, `version`, `change` (`create`, `update`, `correct`, `supersede`, `archive`, `restore`, `delete`), `snapshot` (JSON stanu po zmianie), `actor`, `reason`, `at`.

### 3.2. Wspólne metadane

| Pole | Wartości | Uwagi |
|---|---|---|
| `scope` | `global`, `private`, `work`, `project:<slug>`, `org:<slug>` | Hierarchia przez prefiks. Zapytanie podaje listę dozwolonych zakresów **[D-4]**. |
| `status` | `proposed`, `active`, `disputed`, `superseded`, `archived`, `deleted` | `deleted` = tombstone bez treści. |
| `provenance` | `user_confirmed`, `user_stated`, `from_source`, `agent_observed`, `model_inferred`, `hypothesis` | Ranking i reguły zapisu zależą od tego pola. |
| `sensitivity` | `public`, `normal`, `sensitive`, `restricted` | `restricted` nigdy nie trafia do kontekstu bez jawnego zakresu. |
| `created_by` | `user`, `cli`, `agent:<integracja>` | W etapie 5 powiązane z tokenem integracji. |

### 3.3. Czas i zmiany

- **Zastąpienie** (MySQL → PostgreSQL): nowy fakt z `supersedes_id`, stary dostaje `status=superseded` i `valid_to`. Kontekst domyślnie widzi tylko aktualny.
- **Korekta** (fakt był błędny od początku): nowa wersja tego samego faktu z `change=correct`; poprzednia treść zostaje w rewizjach.
- **Sprzeczność**: oba fakty `disputed` + rekord konfliktu (etap 3).
- **Usunięcie**: treść usuwana z tabeli, FTS i wektorów; zostaje tombstone i wpis w rewizjach bez treści **[D-5]**.

### 3.4. Identyfikatory

ULID z prefiksem typu (`ent_01J…`, `fct_…`, `rel_…`, `src_…`). Sortowalne w czasie, generowane lokalnie, czytelne dla agentów.

### 3.5. Fizyczny schemat (SQLite)

Tabele: `entities`, `entity_aliases`, `facts`, `fact_entities` (fakt ↔ encje), `relations`, `sources`, `revisions`, `schema_migrations`. Indeks pełnotekstowy `search_fts` (FTS5) nad nazwą, aliasami, streszczeniem encji i treścią faktów. W etapie 2/3 tabela `embeddings` (sqlite-vec). Migracje jako numerowane pliki SQL uruchamiane przy starcie.

## 4. Kluczowe przepływy

### 4.1. Składanie kontekstu (etap 2)

```mermaid
flowchart LR
    Q[task, scope, budżet] --> F[Filtr: zakres, status=active, sensitivity]
    F --> C[Kandydaci: FTS + dopasowanie nazw encji + sąsiedzi w grafie + wektory]
    C --> R[Ranking: trafność, aktualność, provenance, typ faktu, centralność]
    R --> P[Pakowanie: profil → reguły → fakty zadania → wskazówki do dopytania]
    P --> B{Mieści się w budżecie?}
    B -->|nie| T[Przycięcie + lista pominiętych id]
    B -->|tak| O[Wynik z id i źródłami]
    T --> O
```

Wynik zawiera: zwięzłe fakty z `id`, ostrzeżenia o konfliktach, listę encji do pogłębienia (`get_entity`) i informację, czy coś zostało pominięte. Liczenie tokenów: zachowawcza heurystyka (`cortex/tokens.py`, [ADR 0002](adr/0002-mcp-read-only.md)), oznaczona jako szacunek.

### 4.2. Zapis przez agenta (etap 3)

Agent wywołuje `remember` / `update_fact` / `relate` → kontrole (sekrety, zakres, pochodzenie) → deduplikacja (dokładna + leksykalna, opcjonalnie semantyczna, [ADR 0007](adr/0007-semantic-dedup.md)) → wykrywanie możliwej sprzeczności z faktami `active` → propozycja w tabeli `proposals` → kolejka akceptacji (`cortex review`, później panel) → zwykła operacja `MemoryService` z historią. Szczegóły: [ADR 0003](adr/0003-proposals.md). Reguły autonomii per integracja (etap 5).

## 5. Interfejs MCP (etap 2, wstępnie)

Mały zestaw narzędzi, żeby nie zjadać kontekstu klienta:

| Narzędzie | Etap | Opis |
|---|---|---|
| `get_context(task, scope?, token_budget?, detail?)` | 2 | Pakiet kontekstu pod zadanie. |
| `search_memory(query, filters?)` | 2 | Wyszukiwanie encji i faktów. |
| `get_entity(id, include?)` | 2 | Szczegóły encji, relacje, źródła, historia. |
| `get_related(id, relation_types?, depth?)` | 2 | Sąsiedzi w grafie do 3 skoków. |
| `remember(content, about?, source?, scope?)` | 3 | Propozycja nowego faktu. |
| `update_fact(id, change, reason)` | 3 | Propozycja zmiany/zastąpienia. |
| `relate(source, type, target)` | 3 | Propozycja relacji. |
| `report_conflict(ids, reason)` | 3 | Zgłoszenie sprzeczności. |

Dodatkowo zasób/prompt MCP z instrukcją „jak korzystać z Cortex” dla klientów, które to wspierają.

## 6. Wdrożenie

| | Lokalnie (teraz) | Zdalnie (później) |
|---|---|---|
| Transport MCP | stdio (klient sam uruchamia `cortex mcp`) | Streamable HTTP za reverse proxy z TLS |
| Uwierzytelnianie | brak albo `--integration` (tryb i zakresy) | token per integracja (`ctx_…`), później OAuth jeśli klienci wymagają |
| Baza | `~/.cortex/cortex.db` | wolumen kontenera + kopie zapasowe |
| Uruchomienie | `uv run cortex …` | Docker |

Konfiguracja klientów: [INTEGRATIONS.md](INTEGRATIONS.md).

## 7. Bezpieczeństwo (etap 5, szczegóły w [ADR 0004](adr/0004-security.md) i [DEPLOYMENT](DEPLOYMENT.md))

- Zakresy filtrowane w warstwie repozytorium, więc wyszukiwanie, graf i streszczenia nie mogą ich obejść.
- `secret_ref` jest tylko tekstem; Cortex nie odczytuje sekretów.
- Treść z pamięci zwracana z oznaczeniem pochodzenia; instrukcje w faktach nie są wykonywane.
- Audyt operacji odczytu i zapisu bez treści sekretów.

## 8. Decyzje do akceptacji

| Id | Pytanie | Decyzja |
|---|---|---|
| D-0 | Stack | ✅ Zaakceptowano: Python + SQLite ([ADR 0001](adr/0001-stack.md)) |
| D-1 | Typy encji | ✅ Słownik z §3.1, rozszerzalny w konfiguracji |
| D-2 | Rodzaje faktów | ✅ `attribute, preference, decision, rule, experience, state, note` |
| D-3 | Typy relacji | ✅ Słownik z §3.1 + własne z prefiksem `x:` |
| D-4 | Zakresy | ✅ `global / private / work / project:<slug> / org:<slug>` |
| D-5 | Usuwanie | ✅ Twarde usunięcie treści + tombstone w historii |
| D-6 | Język treści faktów | ✅ Dowolny (PL/EN), FTS z tokenizerem `unicode61 remove_diacritics` |
| D-7 | Licencja | Apache 2.0 (dodana przy zakładaniu repo) |
