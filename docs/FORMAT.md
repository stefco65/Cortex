# Format eksportu `cortex-jsonl` (wersja 1)

Eksport to plik tekstowy UTF-8, jeden obiekt JSON na linię. Format jest niezależny od języka i silnika bazy: to podstawowa gwarancja, że wiedza nie zostanie zamknięta w jednej implementacji.

## Nagłówek (linia 1)

```json
{"format": "cortex-jsonl", "version": 1, "exported_at": "2026-12-13T18:30:00.123000+00:00"}
```

## Kolejne linie

```json
{"kind": "<rodzaj>", "data": { ...pola obiektu... }}
```

| `kind` | Model | Kolejność w pliku |
|---|---|---|
| `source` | `Source` | 1 |
| `entity` | `Entity` (z `aliases`) | 2 |
| `fact` | `Fact` (z `about_ids`) | 3 |
| `relation` | `Relation` | 4 |
| `revision` | `Revision` (pełna historia, `snapshot` = stan po zmianie) | 5 |
| `proposal` | `Proposal` (propozycje agentów z decyzjami, od etapu 3) | 6 |
| `conflict` | `Conflict` (zgłoszone sprzeczności, od etapu 3) | 7 |

Pola odpowiadają modelom w `src/cortex/models.py` i opisowi w [ARCHITECTURE.md §3](ARCHITECTURE.md). Daty są w ISO 8601 z ofsetem. Obiekty usunięte występują jako tombstone (bez treści), a ich rewizje mają `snapshot: null`.

## Zasady

- Import przyjmuje tylko pustą bazę (`cortex --db nowa.db import plik.jsonl`); scalanie dojdzie w kolejnych etapach.
- Eksport → import → eksport daje identyczne linie (poza `exported_at`); pilnuje tego test `tests/test_jsonl.py`.
- Zmiana niekompatybilna podnosi `version`; importer odrzuca nieznane wersje.
