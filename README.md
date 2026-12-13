# Cortex

Osobista, niezależna od providera pamięć dla AI. Cortex przechowuje wiedzę o użytkowniku, projektach, zasobach, decyzjach i doświadczeniach jako graf encji, faktów i relacji, a agentom (Claude, Codex, Gemini i inni) udostępnia ją przez MCP: tylko potrzebny fragment, w zadanym budżecie tokenów, z podanym źródłem każdego faktu.

> Status: **etap 0, planowanie.** Kod poza szkieletem jeszcze nie powstał. Decyzje oznaczone jako „do akceptacji” czekają na potwierdzenie.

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

## Stack

Python 3.12+ · SQLite (WAL, FTS5, później sqlite-vec) · Pydantic · Typer (CLI) · oficjalne `mcp` SDK (etap 2) · `uv` do zarządzania projektem. Uzasadnienie i alternatywa (Go) w [ADR 0001](docs/adr/0001-stack.md).

## Szybki start (szkielet)

```bash
uv sync
uv run cortex --help
uv run pytest
```

## Klienci docelowi

Claude Code / Claude Desktop, OpenAI Codex (CLI/IDE), Google Gemini CLI. Lokalnie przez MCP stdio, zdalnie przez MCP Streamable HTTP z tokenem per integracja.
