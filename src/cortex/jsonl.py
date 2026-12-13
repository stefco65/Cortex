"""Eksport i import pamięci w formacie JSONL (docs/FORMAT.md)."""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from typing import IO, Any

from pydantic import BaseModel

from cortex.models import Conflict, Entity, Fact, Proposal, Relation, Revision, Source, now
from cortex.store.base import MemoryStore, Snapshot

FORMAT = "cortex-jsonl"
FORMAT_VERSION = 1

_KINDS: dict[str, type[BaseModel]] = {
    "source": Source,
    "entity": Entity,
    "fact": Fact,
    "relation": Relation,
    "revision": Revision,
    "proposal": Proposal,
    "conflict": Conflict,
}


def _lines(snapshot: Snapshot) -> Iterator[dict[str, Any]]:
    groups: Iterable[tuple[str, Iterable[BaseModel]]] = (
        ("source", snapshot.sources),
        ("entity", snapshot.entities),
        ("fact", snapshot.facts),
        ("relation", snapshot.relations),
        ("revision", snapshot.revisions),
        ("proposal", snapshot.proposals),
        ("conflict", snapshot.conflicts),
    )
    for kind, items in groups:
        for item in items:
            yield {"kind": kind, "data": item.model_dump(mode="json")}


def export_jsonl(store: MemoryStore, out: IO[str]) -> int:
    """Zapisuje cały stan magazynu. Zwraca liczbę zapisanych obiektów."""
    header = {"format": FORMAT, "version": FORMAT_VERSION, "exported_at": now().isoformat()}
    out.write(json.dumps(header, ensure_ascii=False) + "\n")
    count = 0
    for line in _lines(store.dump()):
        out.write(json.dumps(line, ensure_ascii=False, sort_keys=True) + "\n")
        count += 1
    return count


def import_jsonl(store: MemoryStore, source: IO[str]) -> int:
    """Wczytuje eksport do pustego magazynu. Zwraca liczbę wczytanych obiektów."""
    if not store.is_empty():
        raise ValueError("Import wymaga pustej bazy (użyj nowego pliku przez --db).")
    first = source.readline()
    try:
        header = json.loads(first)
    except json.JSONDecodeError as exc:
        raise ValueError("Brak nagłówka formatu cortex-jsonl.") from exc
    if header.get("format") != FORMAT:
        raise ValueError(f"Nieznany format {header.get('format')!r}.")
    if header.get("version") != FORMAT_VERSION:
        raise ValueError(f"Nieobsługiwana wersja formatu {header.get('version')!r}.")

    snapshot = Snapshot()
    targets: dict[str, list[Any]] = {
        "source": snapshot.sources,
        "entity": snapshot.entities,
        "fact": snapshot.facts,
        "relation": snapshot.relations,
        "revision": snapshot.revisions,
        "proposal": snapshot.proposals,
        "conflict": snapshot.conflicts,
    }
    count = 0
    for number, raw in enumerate(source, start=2):
        if not raw.strip():
            continue
        record = json.loads(raw)
        kind = record.get("kind")
        if kind not in _KINDS:
            raise ValueError(f"Linia {number}: nieznany rodzaj obiektu {kind!r}.")
        targets[kind].append(_KINDS[kind].model_validate(record["data"]))
        count += 1
    store.load(snapshot)
    return count
