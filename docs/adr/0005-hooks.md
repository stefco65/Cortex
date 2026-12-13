# ADR 0005: Hooki cyklu życia i automatyczne podłączanie klientów

- Status: **zaakceptowany w ramach etapu 6** (do przeglądu przez Kacpra)
- Data: 2026-12-13

## Kontekst

Brief §9.2: sama dostępność MCP nie sprawia, że agent czyta pamięć na starcie i zapisuje ustalenia na końcu. Claude Code, Codex CLI i Gemini CLI mają dziś hooki o niemal identycznym kontrakcie: polecenie, JSON na stdin, JSON na stdout z `hookSpecificOutput.additionalContext`, a przy zatrzymaniu `decision: block` (Gemini: `deny`) z powodem, który staje się nowym poleceniem dla agenta.

## Decyzje

1. **Jedno polecenie `cortex hook <zdarzenie> --client <klient>`** z trzema zdarzeniami: `session-start` (Claude/Codex `SessionStart`, Gemini `SessionStart`), `prompt` (`UserPromptSubmit` / `BeforeAgent`), `stop` (`Stop` / `AfterAgent`). Różnice klientów to tylko nazwy zdarzeń i słowo decyzji.
2. **Projekt rozpoznawany deterministycznie po katalogu roboczym:** atrybut ścieżki encji (`path`, `paths`…), adres zdalnego repozytorium z `.git/config` (atrybut `repository`/`url`…), w ostateczności nazwa katalogu równa nazwie lub aliasowi projektu.
3. **Kontekst przy poleceniu tylko, gdy jest trafny** (pozycje zadania lub zasady powyżej progu), budżet do 600 tokenów, poziom `brief`. Inaczej hook nic nie dodaje, żeby nie zaśmiecać rozmów niezwiązanych z pamięcią.
4. **Zapis bez LLM po stronie Cortex:** zamiast wyciągać fakty z transkryptu, hook `stop` raz na sesję (po ≥ 3 poleceniach albo dużym transkrypcie) prosi agenta, by sam zgłosił trwałe ustalenia przez `remember`. Agent ma pełen kontekst rozmowy, a zgłoszenia i tak przechodzą przez kolejkę propozycji lub auto-akceptację trybu `write`.
5. **Hook nigdy nie psuje sesji:** każdy błąd daje pusty wynik i wpis w `~/.cortex/hooks.log`. Hooki tylko czytają (tryb `read` albo tryb wskazanej integracji) i są audytowane.
6. **`cortex setup`** scala hooki z konfiguracją klienta (cudze hooki zostają, przy pierwszej zmianie powstaje kopia `*.bak-cortex`), dopisuje blok instrukcji między znacznikami do `CLAUDE.md`/`AGENTS.md`/`GEMINI.md` i rejestruje serwer MCP przez CLI klienta. Ustawienia serwera przekazuje zmiennymi środowiskowymi (`CORTEX_DB`, `CORTEX_INTEGRATION`, `CORTEX_AGENT`), bo flagi po nazwie polecenia mogłyby zostać zinterpretowane przez parser klienta. `--remove` cofa wszystko.
7. **Import istniejących notatek** (`cortex import-notes plik.md -e Encja`) tworzy propozycje, nie fakty; przegląd w `cortex review`.

## Konsekwencje

- Codex wymaga ręcznego zaufania nowym hookom (`/hooks`).
- Claude Desktop nie ma hooków; tam działają tylko instrukcje i narzędzia MCP.
- Import historii rozmów (eksporty z Claude/ChatGPT) wymaga ekstrakcji faktów modelem; zostaje na później.
