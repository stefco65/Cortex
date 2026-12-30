# ADR 0006: Panel webowy

- Status: **zaakceptowany w ramach etapu 4** (do przeglądu przez Kacpra)
- Data: 2026-12-13

## Kontekst

Brief §12 i ROADMAP etap 4: człowiek potrzebuje wygodnego miejsca do przeglądania pamięci, poprawiania faktów, akceptowania propozycji agentów i zarządzania integracjami. Wymagania Kacpra: szybko, lekko, rozszerzalnie, najpierw lokalnie, później na serwerze.

## Decyzje

1. **Starlette + Jinja + HTMX, bez kroku budowania.** Starlette i uvicorn są już zależnościami SDK MCP, więc dochodzi tylko Jinja2. FastAPI nie wnosi tu nic poza walidacją JSON API, którego panel nie potrzebuje. HTMX (wyszukiwanie na żywo) jest dołączony jako plik statyczny w pakiecie, a graf rysuje własny `graph.js` z dołączonym d3-force, bez CDN, więc panel działa offline.
2. **Te same usługi co CLI i MCP.** Zapisy idą przez `MemoryService` i `GovernanceService` (walidacja, historia, rewizje), odczyt przez `MemoryReader` (zakresy, `restricted`). Panel nie ma własnej logiki domenowej.
3. **`cortex ui` słucha tylko na localhost.** Inny adres wymaga `--allow-remote`; zalecany dostęp zdalny to tunel SSH (DEPLOYMENT §5). Nagłówek `Host` jest sprawdzany (DNS rebinding).
4. **Dwa rodzaje wejścia.** Klucz panelu (losowany przy starcie albo `CORTEX_UI_KEY`, w linku wypisanym w terminalu) daje pełne prawa właściciela, w tym podgląd danych `restricted`. Token integracji z etapu 5 daje podgląd tylko do odczytu w zakresach tej integracji, bez propozycji, integracji i audytu. Unieważnienie tokenu kończy jego sesje.
5. **Sesja i CSRF.** Sesje w pamięci procesu (12 h bezczynności), ciasteczko `HttpOnly`, `SameSite=Strict`, `Secure` przy HTTPS. Każdy POST wymaga tokenu CSRF. CSP bez skryptów inline i bez `eval`, `X-Frame-Options: DENY`. Po 10 nieudanych logowaniach w minutę kolejne są odrzucane.
6. **Audyt.** Zmiany z panelu trafiają do audytu jako `user:panel` (kanał `panel`), nieudane logowania jako `anonymous`. Rewizje i propozycje zapisują aktora `panel`.
7. **Bezpieczne operacje nieodwracalne.** Twarde usunięcie wymaga przepisania identyfikatora obiektu; token nowej integracji jest pokazywany tylko raz.

## Zmiana 2026-12-29: graf jak w Obsidianie

Kacper chce grafu w stylu Obsidiana, więc układ koncentryczny z Cytoscape (i krótko używany układ kart w kolumnach, v0.11.0) zastąpił graf z siłami: `graph.js` rysuje na canvas, a położenia liczy dołączony `d3-force` (17 KB zamiast ok. 400 KB). Domyślnie widać całą pamięć, a `?focus=` zawęża ją do otoczenia encji. Fakty są osobnymi małymi węzłami. Od v0.13.0 graf wygląda jak nocne niebo (zawsze ciemny): węzły to świecące gwiazdy, a w tle są drobne gwiazdy bez znaczenia, nieklikalne i niepodpisane; przy `prefers-reduced-motion` nic nie migocze. Filtry typów i siły działają po stronie przeglądarki, a po kliknięciu węzła obok pojawiają się fakty i relacje (`/entity/{id}/peek`, `/fact/{id}/peek`). Etykiety słownikowe panel pokazuje po polsku (`web/labels.py`), w bazie i w MCP klucze zostają bez zmian.

## Zmiana 2026-12-30: jeden wygląd całego panelu

Od v0.14.0 cały panel używa palety nocnego nieba z grafu i ma tylko ciemny motyw, żeby przejście między listami a grafem nie zmieniało kolorów. Nawigacja jest w bocznym menu (na telefonie pod przyciskiem Menu, `panel.js`). Typ encji pokazuje gwiazda w tym samym kolorze co węzeł w grafie. Identyfikatory, historia i audyt są schowane w szczegółach, wartości słownikowe są po polsku, a daty w czasie lokalnym maszyny, na której działa panel.

## Konsekwencje

- Restart `cortex ui` wylogowuje (sesje w pamięci); przy stałym `CORTEX_UI_KEY` link z klucza dalej działa.
- Edycja przez integrację w trybie `propose` z poziomu panelu nie jest obsługiwana; agenci zapisują przez MCP.
- Panel to osobny proces od serwera MCP; obaj korzystają z tej samej bazy SQLite (WAL).
