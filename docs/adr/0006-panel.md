# ADR 0006: Panel webowy

- Status: **zaakceptowany w ramach etapu 4** (do przeglądu przez Kacpra)
- Data: 2026-12-13

## Kontekst

Brief §12 i ROADMAP etap 4: człowiek potrzebuje wygodnego miejsca do przeglądania pamięci, poprawiania faktów, akceptowania propozycji agentów i zarządzania integracjami. Wymagania Kacpra: szybko, lekko, rozszerzalnie, najpierw lokalnie, później na serwerze.

## Decyzje

1. **Starlette + Jinja + HTMX, bez kroku budowania.** Starlette i uvicorn są już zależnościami SDK MCP, więc dochodzi tylko Jinja2. FastAPI nie wnosi tu nic poza walidacją JSON API, którego panel nie potrzebuje. HTMX (wyszukiwanie na żywo) jest dołączony jako plik statyczny w pakiecie, a graf rysuje własny `graph.js`, bez CDN, więc panel działa offline.
2. **Te same usługi co CLI i MCP.** Zapisy idą przez `MemoryService` i `GovernanceService` (walidacja, historia, rewizje), odczyt przez `MemoryReader` (zakresy, `restricted`). Panel nie ma własnej logiki domenowej.
3. **`cortex ui` słucha tylko na localhost.** Inny adres wymaga `--allow-remote`; zalecany dostęp zdalny to tunel SSH (DEPLOYMENT §5). Nagłówek `Host` jest sprawdzany (DNS rebinding).
4. **Dwa rodzaje wejścia.** Klucz panelu (losowany przy starcie albo `CORTEX_UI_KEY`, w linku wypisanym w terminalu) daje pełne prawa właściciela, w tym podgląd danych `restricted`. Token integracji z etapu 5 daje podgląd tylko do odczytu w zakresach tej integracji, bez propozycji, integracji i audytu. Unieważnienie tokenu kończy jego sesje.
5. **Sesja i CSRF.** Sesje w pamięci procesu (12 h bezczynności), ciasteczko `HttpOnly`, `SameSite=Strict`, `Secure` przy HTTPS. Każdy POST wymaga tokenu CSRF. CSP bez skryptów inline i bez `eval`, `X-Frame-Options: DENY`. Po 10 nieudanych logowaniach w minutę kolejne są odrzucane.
6. **Audyt.** Zmiany z panelu trafiają do audytu jako `user:panel` (kanał `panel`), nieudane logowania jako `anonymous`. Rewizje i propozycje zapisują aktora `panel`.
7. **Bezpieczne operacje nieodwracalne.** Twarde usunięcie wymaga przepisania identyfikatora obiektu; token nowej integracji jest pokazywany tylko raz.

## Zmiana 2026-12-29: graf bez Cytoscape.js

Układ koncentryczny z Cytoscape nakładał podpisy na linie i prowadził linie pod obcymi węzłami, przez co graf sugerował nieistniejące relacje. Zastąpił go `graph.js`: encje to karty HTML, linie to SVG, każdy krok od środka to osobna kolumna (po lewej encje wskazujące na środek, po prawej wskazywane), a linie biegną tylko w przerwach między kolumnami. Powyżej ośmiu sąsiadów reszta jest zwinięta pod „Pokaż jeszcze N”. Obok grafu widać fakty i relacje wybranej encji (`/entity/{id}/peek`). Etykiety słownikowe panel pokazuje po polsku (`web/labels.py`), w bazie i w MCP klucze zostają bez zmian.

## Konsekwencje

- Restart `cortex ui` wylogowuje (sesje w pamięci); przy stałym `CORTEX_UI_KEY` link z klucza dalej działa.
- Edycja przez integrację w trybie `propose` z poziomu panelu nie jest obsługiwana; agenci zapisują przez MCP.
- Panel to osobny proces od serwera MCP; obaj korzystają z tej samej bazy SQLite (WAL).
