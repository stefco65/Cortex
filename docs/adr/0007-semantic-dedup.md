# ADR 0007: Deduplikacja semantyczna jako opcjonalny dodatek

- Status: **zaakceptowany** (Kacper, 2026-12-13: „dodaj go”)
- Data: 2026-12-13

## Kontekst

Deduplikacja leksykalna (ADR 0003) nie łapie parafraz: „lubię ciemny motyw w edytorze” i „preferuję nocny tryb IDE” to ten sam fakt innymi słowami. Brief i ADR 0001 zakładały lokalny model embeddingów, ale bez wymuszania ciężkiej zależności na każdej instalacji.

## Decyzje

1. **Opcjonalny dodatek `semantic`** (`uv sync --extra semantic`): `fastembed` (ONNX Runtime, bez PyTorcha) i `numpy`. Bez dodatku Cortex działa jak dotąd.
2. **Model domyślny: `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`** w skwantyzowanej wersji ONNX (ok. 220 MB na dysku, 384 wymiary). Wybrany, bo jest trenowany właśnie do wykrywania parafraz, obsługuje polski i angielski, nie wymaga prefiksów i działa na CPU w milisekundach. Model zmienia się w `config.toml` (`[semantic] model = "..."`).
3. **Wektory w tej samej bazie SQLite** (tabela `embeddings`, migracja 0004), float32, znormalizowane. Podobieństwo liczy numpy (iloczyn skalarny). `sqlite-vec` okazał się zbędny przy skali osobistej pamięci (dziesiątki tysięcy faktów to kilkanaście MB i milisekundy), a rozszerzenia SQLite bywają niedostępne w Pythonie na macOS. Można go dodać później bez zmiany interfejsu.
4. **Włączenie jawne: `cortex semantic index`** pobiera model do `~/.cortex/models` (raz) i liczy wektory aktywnych faktów. Dopóki indeksu nie ma, model nie jest nawet wczytywany. Później model ładuje się tylko z dysku (bez sieci), a wektory nowych i zmienionych faktów są dociągane przy kontroli propozycji. `cortex semantic off` usuwa wektory, `cortex semantic status` pokazuje stan.
5. **Połączenie z kontrolą propozycji:** kandydaci semantyczni (top 15, podobieństwo ≥ 0,6, tylko widoczni dla integracji) dołączają do kandydatów z FTS i faktów encji. Duplikat: leksykalnie ≥ 0,88 **albo** znaczeniowo ≥ 0,88, przy tych samych liczbach. Możliwa sprzeczność wynika tylko z reguły leksykalnej (ta sama encja i rodzaj faktu, podobieństwo ≥ 0,45). Trafienia znaczeniowe od 0,75 do progu duplikatu trafiają do osobnej listy `similar` („podobne, sprawdź”). Progi zmienia `[semantic] duplicate` / `similar`. Wynik trafia do `checks` z polem `semantic`, widocznym w panelu i CLI.

   Korekta po teście na prawdziwym modelu (Mac Kacpra, 2026-12-13): parafrazy dostają 0,90–0,92, a prawdziwe zaprzeczenia 0,42–0,82. Model nie odróżnia więc parafrazy od zaprzeczenia, dlatego próg duplikatu obniżono z 0,93 do 0,88, a podobieństwo znaczeniowe samo nie oznacza już sprzeczności.
6. **Nigdy nie blokuje zapisu:** brak pakietu, modelu albo błąd modelu oznacza ciche przejście na samą deduplikację leksykalną (ostrzeżenie w logu).
7. **Prywatność:** usunięcie faktu usuwa też jego wektor; nieaktywne fakty tracą wektory przy synchronizacji.

## Konsekwencje

- Progi skalibrowano na kilku parach z Maca Kacpra; przy większej pamięci warto je jeszcze sprawdzić (`cortex semantic status`, panel pokazuje procent podobieństwa).
- Ten sam indeks może później posłużyć do wyszukiwania hybrydowego w `search_memory` i `get_context`.
