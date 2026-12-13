# ADR 0003: Zapis przez propozycje, deduplikacja i konflikty

- Status: **zaakceptowany w ramach etapu 3** (do przeglądu przez Kacpra)
- Data: 2026-12-13

## Kontekst

Etap 3 pozwala agentom rozwijać pamięć. Brief (§10.3) stawia ochronę przed degradacją wiedzy jako kluczowy problem: halucynacja jednego modelu nie może stać się „faktem” dla kolejnych. Na start obowiązuje tryb **propozycji**.

## Decyzje

1. **Osobna tabela `proposals` zamiast faktów ze statusem `proposed`.** Agent może zaproponować nie tylko nowy fakt, ale też zastąpienie, korektę, archiwizację i relację, a nawet nową encję razem z faktem. Jedna kolejka obsługuje wszystkie rodzaje, a tabele `facts` i indeks FTS zawierają wyłącznie wiedzę zatwierdzoną, więc kontekst i wyszukiwanie nie muszą niczego odfiltrowywać. Status `proposed` w modelu zostaje na przyszłość (np. import do przeglądu).
2. **Akceptacja wykonuje zwykłą operację `MemoryService`.** Autorem obiektu jest agent (`created_by = agent:<nazwa>`), a rewizja ma powód „akceptacja prp_… (kto)”. Historia pokazuje więc, kto zaproponował i kto zatwierdził. Źródło z propozycji jest tworzone dopiero przy akceptacji.
3. **Deduplikacja leksykalna teraz, semantyczna później.** Identyczna treść po normalizacji (małe litery, bez ogonków i interpunkcji) nie tworzy propozycji. Podobieństwo = średnia z Jaccarda na rdzeniach słów i `SequenceMatcher`; ≥ 0,88 to możliwy duplikat (chyba że różnią się liczby), 0,45–0,88 przy tej samej encji i rodzaju faktu to możliwa sprzeczność. Embeddingi (sqlite-vec + lokalny model) poprawią wykrywanie parafraz; dojdą, gdy Kacper uzna, że warto dodać zależność od modelu (~100 MB).
4. **Konflikty to zgłoszenia, nie zmiany.** `report_conflict` tworzy rekord `cfl_…` i nie zmienia faktów; kontekst oznacza fakty z otwartym konfliktem. Użytkownik może oznaczyć fakty jako `disputed` (`cortex conflict dispute`), zachować jeden (`resolve --keep`, reszta do archiwum) albo odrzucić zgłoszenie (`--dismiss`).
5. **Twarde ograniczenia dla agentów:** brak sekretów w treści (hasła, tokeny, klucze, hasła w URL), limit 1000 znaków na fakt, zakaz `provenance = user_confirmed`, zapis tylko w zakresach dozwolonych dla połączenia (`cortex mcp -s …`).
6. **Mniej narzędzi.** `report_task_outcome` z briefu pominięto: wnioski z zadania to fakty `experience`/`state` zgłaszane przez `remember`. Cztery narzędzia zapisu: `remember`, `update_fact`, `relate`, `report_conflict`. `cortex mcp --read-only` ukrywa je całkowicie.

## Konsekwencje

- Tryby „ograniczony zapis” (automatyczna akceptacja wybranych kategorii) i uprawnienia per token to etap 5; `GovernanceService` jest jedynym miejscem, gdzie trzeba je dodać.
- Panel (etap 4) dostanie gotowe operacje: lista propozycji, akceptacja z edycją, zastąpienie, odrzucenie, konflikty.
