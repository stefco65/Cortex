# ADR 0002: Serwer MCP tylko do odczytu i składanie kontekstu

- Status: **zaakceptowany w ramach etapu 2** (do przeglądu przez Kacpra)
- Data: 2026-12-13

## Kontekst

Etap 2 udostępnia pamięć agentom (Claude, Codex, Gemini) przez MCP. Roadmapa zakładała `tiktoken` do liczenia tokenów i oficjalne SDK `mcp`.

## Decyzje

1. **SDK `mcp` 2.x (`MCPServer`), przypięte `>=2.3,<3`.** Wersja 2 zmieniła API względem 1.x (`FastMCP` → `MCPServer`, pola w `snake_case`). Rdzeń nie zależy od SDK: serwer to cienki adapter w `cortex/mcp_server.py`, więc zmiana SDK dotyczy jednego pliku.
2. **Heurystyka zamiast `tiktoken`.** Każdy klient liczy tokeny innym tokenizerem, więc dokładna liczba nie istnieje. `tiktoken` przy pierwszym użyciu pobiera słownik z internetu (problem offline) i jest kolejną zależnością natywną. `cortex/tokens.py` szacuje zachowawczo (≈3,2 znaku na token, dopłata za znaki spoza ASCII, stały koszt id); wynik jest zawsze oznaczony jako szacunek. Gdy okaże się zbyt grubą miarą, można podmienić funkcję `estimate_tokens`.
3. **Kontrola dostępu w warstwie `MemoryReader`.** Adaptery tylko do odczytu korzystają z `MemoryReader`, który filtruje zakres, status i wrażliwość (`restricted` tylko przy dosłownie podanym zakresie). Serwer dostaje listę dozwolonych zakresów z linii poleceń (`cortex mcp -s …`); agent może ją tylko zawęzić. W etapie 5 lista będzie przypisana do tokenu integracji.
4. **Połączenie z bazą na każde wywołanie narzędzia.** SDK wykonuje synchroniczne narzędzia w wątkach, a połączenie SQLite nie powinno być między nimi dzielone. Otwarcie pliku SQLite trwa milisekundy, a serwer od razu widzi zmiany z CLI.
5. **`get_context` zwraca Markdown, pozostałe narzędzia JSON.** Kontekst jest czytany przez model, więc liczy się zwięzłość; wyszukiwanie i szczegóły encji są danymi strukturalnymi (`structuredContent`).
6. **Ranking deterministyczny, bez embeddingów.** Kandydaci z FTS (słowa zadania bez słów funkcyjnych, z przycięciem końcówek jako prostym rdzeniem dla polskiej odmiany), z faktów encji pasujących do zadania i ich sąsiadów w grafie. Wynik: trafność × rodzaj faktu × pochodzenie × aktualność. Embeddingi dochodzą w etapie 3.

## Konsekwencje

- Narzędzia zapisu (`remember`, `update_fact`) pojawią się w etapie 3 jako osobne narzędzia, nadal przez `MemoryService`.
- Transport HTTP działa już teraz (`--transport http`), ale bez uwierzytelniania; do etapu 5 tylko na `127.0.0.1`.
