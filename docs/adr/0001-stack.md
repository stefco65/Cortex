# ADR 0001: Stack technologiczny

- Status: **zaakceptowany** (Kacper, 2026-12-13)
- Data: 2026-12-13

## Kontekst

Wymagania od właściciela:

- na start działa lokalnie, docelowo na zdalnym serwerze;
- szybki i lekki zasobowo;
- łatwo rozszerzalny o przydatne biblioteki;
- kluczowi klienci: Claude (Code/Desktop), Codex (OpenAI), Gemini CLI (Google), wszyscy przez MCP.

Z briefu wynikają też przyszłe potrzeby: wyszukiwanie semantyczne (embeddingi), ekstrakcja faktów z rozmów przez tani lub lokalny model, deduplikacja, ranking i liczenie tokenów. To są zadania, w których ekosystem bibliotek waży najwięcej.

## Decyzja

| Warstwa | Wybór | Dlaczego |
|---|---|---|
| Język | **Python 3.12+** | Najszersze zaplecze bibliotek AI/NLP (embeddingi, tokenizery, lokalne modele, klienci wszystkich providerów). Oficjalne MCP SDK jest dojrzałe. |
| Zarządzanie projektem | **uv** | Szybka instalacja, lockfile, jeden binarny tool. |
| Magazyn | **SQLite** (tryb WAL) | Zero dodatkowych procesów, jeden plik, łatwy backup, świetna wydajność dla jednego użytkownika. |
| Wyszukiwanie pełnotekstowe | **SQLite FTS5** | Wbudowane, bez zewnętrznej usługi. |
| Wyszukiwanie semantyczne (etap 2–3) | **sqlite-vec** | Wektory w tym samym pliku bazy, bez osobnej bazy wektorowej. |
| Graf | tabele relacji + rekurencyjne CTE w SQLite | Głębokość 1–3 skoków wystarcza; osobna baza grafowa byłaby nadmiarem. |
| Modele danych | **Pydantic v2** | Walidacja, serializacja JSON, schematy dla narzędzi MCP za darmo. |
| CLI | **Typer** | Mało kodu, podpowiedzi, help. |
| MCP (etap 2) | oficjalne **`mcp` SDK** | stdio lokalnie, Streamable HTTP zdalnie; obsługiwane przez Claude, Codex i Gemini CLI. |
| Testy / jakość | pytest, ruff, mypy (lub pyright) | Standard. |
| Wdrożenie zdalne (etap 5) | kontener Docker + reverse proxy z TLS | Ten sam kod co lokalnie, tylko inny transport. |

Kluczowa zasada: logika (`core`) nie zależy od MCP ani od SQLite. MCP, CLI, przyszłe REST API i panel to tylko adaptery. Magazyn jest za interfejsem repozytorium, więc migracja na PostgreSQL (z pgvector) przy pracy zdalnej i większej skali jest możliwa bez przepisywania logiki.

## Koszt zasobów

Proces Pythona z SQLite zużywa w spoczynku rzędu kilkudziesięciu MB RAM. Dla osobistej pamięci z dziesiątkami tysięcy faktów zapytania FTS i filtrowanie w SQLite trwają milisekundy. Ciężkie elementy (lokalny model embeddingów) będą opcjonalne i ładowane leniwie.

## Rozważona alternatywa: Go

Go z oficjalnym MCP Go SDK i SQLite (np. `modernc.org/sqlite`, bez CGO).

- **Za:** jeden statyczny plik binarny, ~10–20 MB RAM, natychmiastowy start, banalne wdrożenie na serwerze.
- **Przeciw:** znacznie słabszy ekosystem do embeddingów, tokenizacji i ekstrakcji wiedzy przez LLM; te części i tak skończyłyby jako wywołania zewnętrznych usług albo osobny proces w Pythonie.

Wybór Go ma sens, jeśli najważniejsze są minimalne zasoby i prostota wdrożenia, a całą „inteligencję” (embeddingi, ekstrakcję) oddajemy zewnętrznym API.

## Inne odrzucone opcje

- **TypeScript/Node:** najpełniejsze MCP SDK, ale cięższy runtime niż Go i słabsze biblioteki ML niż Python.
- **Rust:** najwyższa wydajność, ale wolniejszy rozwój i mniej gotowych bibliotek do tego problemu.
- **Neo4j / osobna baza wektorowa:** dodatkowe procesy i RAM bez realnej korzyści przy tej skali.

## Konsekwencje

- Na serwerze potrzebny jest runtime Pythona (rozwiązane przez obraz Docker).
- Model danych i format eksportu (JSONL) są niezależne od języka, więc ewentualna zmiana stacku nie oznacza utraty wiedzy.
