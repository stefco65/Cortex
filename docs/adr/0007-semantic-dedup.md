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
5. **Połączenie z kontrolą propozycji:** kandydaci semantyczni (top 15, podobieństwo ≥ 0,6, tylko widoczni dla integracji) dołączają do kandydatów z FTS i faktów encji. Duplikat: leksykalnie ≥ 0,88 **albo** znaczeniowo ≥ 0,93, przy tych samych liczbach. Możliwa sprzeczność: ta sama encja i rodzaj faktu oraz leksykalnie ≥ 0,45 **albo** znaczeniowo ≥ 0,75. Progi zmienia `[semantic] duplicate` / `conflict`. Wynik trafia do `checks` z polem `semantic`, widocznym w panelu i CLI.
6. **Nigdy nie blokuje zapisu:** brak pakietu, modelu albo błąd modelu oznacza ciche przejście na samą deduplikację leksykalną (ostrzeżenie w logu).
7. **Prywatność:** usunięcie faktu usuwa też jego wektor; nieaktywne fakty tracą wektory przy synchronizacji.

## Konsekwencje

- Progi zostały dobrane na podstawie typowych wartości dla tego modelu, bez kalibracji na danych Kacpra (środowisko, w którym powstał kod, nie ma dostępu do Hugging Face). Warto je sprawdzić na prawdziwej pamięci (`cortex semantic status`, panel pokazuje procent podobieństwa).
- Ten sam indeks może później posłużyć do wyszukiwania hybrydowego w `search_memory` i `get_context`.
