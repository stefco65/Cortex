# ADR 0008: Import historii rozmów jako propozycje

- Status: **zaakceptowany** (Kacper, 2026-12-13: „pracuj dalej”)
- Data: 2026-12-13

## Kontekst

Najwięcej wiedzy o użytkowniku leży w dotychczasowych rozmowach z asystentami: w eksportach ChatGPT i Claude.ai oraz w zapisach sesji Claude Code, Codex i Gemini CLI na dysku. ADR 0005 odłożył ich import, bo wybór faktów z rozmowy wymaga oceny, a Cortex nie ma własnego modelu.

## Decyzje

1. **`cortex import-chats [ścieżki] [--local]`** czyta pliki i katalogi; format rozpoznaje po zawartości (`--format` wymusza). `--local` bierze domyślne katalogi: `~/.claude/projects`, `~/.codex/sessions`, `~/.gemini/tmp`.
2. **Wspólny model rozmowy** (wypowiedzi użytkownika i asystenta). Pomijane są: wiadomości systemowe i ukryte, porzucone gałęzie ChatGPT (liczy się ścieżka do `current_node`), wyniki narzędzi, wpisy meta i treści wstrzykiwane przez narzędzia (`<environment_context>`, `<command-…>`, AGENTS.md…).
3. **Dwa ekstraktory:**
   - `rules` (domyślny, offline): zdania użytkownika z wyraźną deklaracją: preferencją („wolę”, „I prefer”), zasadą („zawsze/nigdy …”), decyzją („zdecydowaliśmy”, „let's go with”), cechą („używam”, „I work at”). Pomija pytania, kod i długie wklejki. Pochodzenie `user_stated`, bo to dosłowne zdanie użytkownika.
   - `claude` (dodatek `llm`, `anthropic` SDK): model dostaje rozmowę i listę znanych encji, a zwraca do 10 faktów w schemacie JSON (structured outputs). Pochodzenie `model_inferred`. Domyślny model to `claude-opus-5-5` z niskim `effort`. Inny model wybiera `--model`, np. `claude-haiku-5-5` przy dużych eksportach. Wypowiedzi asystenta są skracane do 600 znaków, bo fakty pochodzą od użytkownika. Długie rozmowy są dzielone na kawałki po ok. 60 tys. znaków. Odmowa modelu pomija kawałek, a błąd API pomija rozmowę, ale nie przerywa importu. Rozmowy trafiają do Anthropic API tylko po jawnym wyborze `-x claude`.
4. **Tylko propozycje.** Każdy kandydat przechodzi przez `GovernanceService.propose_fact`, czyli blokadę sekretów, deduplikację (także semantyczną) i kolejkę akceptacji (`cortex review`, panel). Źródło propozycji to `conversation` z tytułem, ścieżką pliku i krótkim cytatem.
5. **Encja faktu:** preferencje trafiają do profilu (osoba w zakresie `global`/`private`, albo `--profile`). Decyzje, zasady i cechy z sesji agentów kodujących trafiają do projektu rozpoznanego po katalogu roboczym (jak w hookach). Model może wskazać nową encję z typem, a wtedy propozycja tworzy ją razem z faktem.
6. **Bez przechowywania rozmów.** Tabela `chat_imports` (migracja 0005) zapisuje tylko klucz rozmowy, skrót treści, ekstraktor i liczniki. Ponowny import pomija rozmowy bez zmian (`--force` wymusza). `--dry-run` pokazuje kandydatów i nic nie zapisuje. Do tego `--since` i `--limit`.

## Konsekwencje

- Ekstraktor regułowy jest konserwatywny i nie złapie faktów podanych mimochodem. Do pełnego importu służy `-x claude`.
- Gemini w aplikacji webowej (Google Takeout, HTML) nie jest obsługiwany, tylko Gemini CLI.
- Formaty eksportów zmieniają się bez zapowiedzi, więc czytniki są tolerancyjne (pomijają nieznane wpisy), a testy opisują przyjęte kształty danych.
