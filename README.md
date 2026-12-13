# Cortex

Osobista, niezależna od providera pamięć dla AI. Cortex przechowuje wiedzę o użytkowniku, projektach, zasobach, decyzjach i doświadczeniach jako graf encji, faktów i relacji, a agentom (Claude, Codex, Gemini i inni) udostępnia ją przez MCP: tylko potrzebny fragment, w zadanym budżecie tokenów, z podanym źródłem każdego faktu.

> Status: **etapy 1–6 gotowe.** Model danych z historią wersji, wyszukiwanie, graf, CLI, serwer MCP dla Claude, Codex i Gemini (`get_context` w budżecie tokenów), zapis agentów przez kolejkę propozycji z wykrywaniem duplikatów i sprzeczności, integracje z tokenami i trybami zapisu, audyt, serwer zdalny (HTTP + Docker + Caddy), hooki dla Claude Code, Codex i Gemini (`cortex setup`), panel webowy (`cortex ui`).

## Po co

- Jedno źródło wiedzy dla wielu modeli i narzędzi zamiast osobnych pamięci każdego providera.
- Mały, trafny kontekst zamiast całej historii rozmów.
- Kontrola użytkownika: źródło, status i historia każdego faktu; zapis przez agentów domyślnie jako propozycja do akceptacji.
- Sekrety nigdy nie trafiają do grafu, tylko referencje do nich.

Pełny brief produktowy: [docs/BRIEF.md](docs/BRIEF.md).

## Dokumenty

| Dokument | Zawartość |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Architektura, model danych, przepływy, decyzje do akceptacji |
| [docs/ROADMAP.md](docs/ROADMAP.md) | Etapy 1–6, etap 1 rozpisany na zadania |
| [docs/adr/0001-stack.md](docs/adr/0001-stack.md) | Wybór stacku i alternatywy |
| [docs/FORMAT.md](docs/FORMAT.md) | Format eksportu i importu JSONL |
| [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md) | Podłączenie Claude Code/Desktop, Codex CLI i Gemini CLI przez MCP |
| [docs/adr/0002-mcp-read-only.md](docs/adr/0002-mcp-read-only.md) | Decyzje etapu 2: MCP, budżet tokenów, dostęp |
| [docs/adr/0003-proposals.md](docs/adr/0003-proposals.md) | Decyzje etapu 3: propozycje, duplikaty, konflikty |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Serwer zdalny: integracje i tokeny, Docker + Caddy, audyt, kopie |
| [docs/adr/0004-security.md](docs/adr/0004-security.md) | Decyzje etapu 5: tokeny, tryby zapisu, audyt |
| [docs/adr/0005-hooks.md](docs/adr/0005-hooks.md) | Decyzje etapu 6: hooki, `cortex setup`, import notatek |
| [docs/adr/0009-live-capture.md](docs/adr/0009-live-capture.md) | Wyodrębnianie wiedzy w locie: kolejka, prefiltr, ekstraktor, decyzje |

## Stack

Python 3.12+ · SQLite (WAL, FTS5, później sqlite-vec) · Pydantic · Typer (CLI) · oficjalne `mcp` SDK 2.x · `uv` do zarządzania projektem. Uzasadnienie i alternatywa (Go) w [ADR 0001](docs/adr/0001-stack.md).

## Szybki start

```bash
uv sync
uv run cortex init            # tworzy ~/.cortex/cortex.db
uv run cortex demo            # opcjonalnie: fikcyjne dane do zabawy (tylko pusta baza)
uv run cortex search postgres
uv run cortex entity show "Sklep Demo"
uv run cortex related Ja --depth 3
```

## Deduplikacja semantyczna (opcjonalnie)

```bash
uv tool install --editable '.[semantic]'   # albo: uv sync --extra semantic
cortex semantic index                      # pobiera model (~220 MB, raz) i liczy wektory faktów
cortex semantic status
```

Lokalny, wielojęzyczny model wykrywa parafrazy („lubię ciemny motyw” ≈ „preferuję tryb nocny”) w propozycjach agentów, obok deduplikacji leksykalnej. Działa offline po pierwszym pobraniu; bez dodatku Cortex działa jak dotąd. Szczegóły: [ADR 0007](docs/adr/0007-semantic-dedup.md).

## Import historii rozmów

```bash
cortex import-chats ~/Downloads/chatgpt/conversations.json --dry-run   # podgląd kandydatów
cortex import-chats ~/Downloads/claude-export/ --local                # eksport Claude.ai + sesje z dysku
uv tool install --editable '.[llm]'                                     # opcjonalnie: ekstrakcja modelem
cortex import-chats --local -x claude --since 2026-10-01                # wymaga ant auth login albo ANTHROPIC_API_KEY
```

Obsługiwane: eksporty ChatGPT i Claude.ai, sesje Claude Code, Codex i Gemini CLI. Wybrane fakty trafiają do kolejki propozycji (`cortex review`, panel), a treść rozmów nie jest przechowywana. Szczegóły: [ADR 0008](docs/adr/0008-chat-import.md).

## Wiedza w locie

Każde Twoje polecenie w Claude Code, Codex i Gemini CLI może być analizowane w tle: „mam wzrost 195” trafia do profilu jako fakt `body.height`, a późniejsze „mam 190 cm” staje się propozycją zmiany.

```bash
uv tool install --editable '.[llm]'      # ekstraktor Claude (Haiku 5.5)
cortex setup                             # hook polecenia w klientach
cortex capture on                        # albo: -x ollama (model lokalny), -x rules (offline)
cortex ingest "mam wzrost 195" --wait    # próba bez klienta
cortex capture status                    # dzisiejsze liczby; panel: zakładka „Dziś”
```

Hook nie czeka na model: tekst (bez sekretów) idzie do kolejki, tani prefiltr odrzuca zwykłe polecenia, a ekstraktor zwraca fakty z kategorią, wartością i pewnością. Bezpieczne fakty o Tobie zapisują się same; zasady, decyzje, zmiany wartości, nowe encje i sekrety (tylko jako referencja) czekają na akceptację. Inne czaty: `POST /ingest` na serwerze HTTP. Szczegóły: [ADR 0009](docs/adr/0009-live-capture.md).

## Panel webowy

```bash
cortex ui            # wypisuje link z kluczem: http://localhost:8770/login?key=...
cortex ui --open     # od razu otwiera przeglądarkę
```

Wyszukiwarka z filtrami, szczegóły encji i faktów z historią (edycja, korekta, zastąpienie, archiwizacja, usuwanie), eksplorator grafu (1–3 kroki), podgląd kontekstu w budżecie tokenów (także „oczami” wybranej integracji), kolejka propozycji, konflikty, integracje z tokenami i audyt. Panel słucha tylko na localhost; klucz panelu daje pełne prawa, a token integracji wpuszcza w trybie tylko do odczytu, w jej zakresach. Stały klucz: zmienna `CORTEX_UI_KEY`. Szczegóły: [ADR 0006](docs/adr/0006-panel.md).

## Pamięć w agentach (MCP)

```bash
uv tool install --editable .                       # polecenie `cortex` w PATH
cortex context "dodaj płatności do sklepu"         # podgląd tego, co dostanie agent
cortex setup                                       # MCP + hooki + instrukcje dla Claude Code, Codex, Gemini

cortex review                                      # zatwierdź to, co agenci chcą zapamiętać
cortex conflict list                               # zgłoszone sprzeczności
```

Serwer zdalny z tokenami per klient, trybami `read`/`propose`/`write` i audytem: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

Agenci nie zmieniają pamięci wprost: `remember`, `update_fact`, `relate` i `report_conflict` tworzą propozycje i zgłoszenia, które zatwierdzasz w `cortex review`. `--read-only` wyłącza zapis.

Szczegóły, Claude Desktop, ograniczanie zakresów (`cortex mcp -s work -s 'project:*'`) i transport HTTP: [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md).

Bazę wskazuje `--db`, zmienna `CORTEX_DB` albo `db_path` w `~/.cortex/config.toml`. Każda komenda przyjmuje `--json`, co przyda się skryptom i agentom.

## Praca z pamięcią (CLI)

```bash
# Encje: typ z ARCHITECTURE §3.1 albo własny z prefiksem x:
cortex entity add project Cortex -m "Pamięć dla AI" -a ctx -s project:cortex
cortex entity add resource dev-db -s work --attr secret_ref=vault://dev-db --attr allowed_operations='["read_schema"]'
cortex entity list -s 'project:*'
cortex entity edit Cortex --summary "Osobista pamięć dla AI" -r "doprecyzowanie"

# Źródła i fakty (fakt dziedziczy zakres encji)
cortex source add conversation --title "Ustalenia z 13.12"
cortex fact add Cortex "Cortex przechowuje dane w SQLite." -k decision --about SQLite --source src_...
cortex fact correct fct_... "Poprawiona treść" -r "literówka"      # błąd od początku: ta sama wersja faktu +1
cortex fact supersede fct_... "Nowy stan" -r "migracja"            # świat się zmienił: nowy fakt, stary w historii

# Relacje i graf
cortex relate Cortex uses SQLite
cortex related Cortex --depth 2 --type uses

# Wyszukiwanie, historia, cykl życia
cortex search "baza danych" -s work -s 'project:*' -o fact -t decision
cortex history fct_...
cortex archive ent_... ; cortex restore ent_...
cortex delete fct_... -r "prośba o usunięcie"   # trwale usuwa treść, także z historii i indeksu

# Kopia zapasowa / przenosiny
cortex export backup.jsonl
cortex --db nowa.db import backup.jsonl
```

Cortex odrzuca atrybuty wyglądające na sekrety (`password`, `token`, `api_key`…). Zapisuj tylko referencje (`secret_ref`).

## Rozwój

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run mypy
```

## Klienci docelowi

Claude Code / Claude Desktop, OpenAI Codex (CLI/IDE), Google Gemini CLI. Lokalnie przez MCP stdio, zdalnie przez MCP Streamable HTTP z tokenem per integracja.
