"""Identyfikatory: ULID z prefiksem typu obiektu (np. ``ent_01J...``)."""

from __future__ import annotations

import os
import threading
import time

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32

PREFIXES = {
    "entity": "ent",
    "fact": "fct",
    "relation": "rel",
    "source": "src",
    "revision": "rev",
    "proposal": "prp",
    "conflict": "cfl",
    "integration": "int",
    "audit": "aud",
    "capture": "cap",
}


_last = [0, 0]  # ostatni (czas w ms, część losowa) dla monotoniczności
_lock = threading.Lock()


def ulid(timestamp_ms: int | None = None) -> str:
    """Zwraca 26-znakowy ULID: 48 bitów czasu w ms + 80 bitów losowych.

    W obrębie tej samej milisekundy część losowa jest zwiększana o 1 (monotoniczny ULID),
    więc identyfikatory tworzone kolejno sortują się w kolejności utworzenia.
    """
    ts = int(time.time() * 1000) if timestamp_ms is None else timestamp_ms
    with _lock:
        if ts <= _last[0] and timestamp_ms is None:
            ts, rand = _last[0], _last[1] + 1
        else:
            rand = int.from_bytes(os.urandom(10), "big") >> 1  # zapas na inkrementację
        _last[0], _last[1] = ts, rand
    value = (ts << 80) | rand
    chars = []
    for _ in range(26):
        chars.append(_ALPHABET[value & 0x1F])
        value >>= 5
    return "".join(reversed(chars))


def new_id(object_type: str) -> str:
    """Nowy identyfikator dla typu obiektu, np. ``new_id("fact")`` -> ``fct_01J...``."""
    return f"{PREFIXES[object_type]}_{ulid()}"


def object_type_of(object_id: str) -> str | None:
    """Typ obiektu na podstawie prefiksu identyfikatora albo ``None``."""
    prefix = object_id.split("_", 1)[0]
    for object_type, known in PREFIXES.items():
        if known == prefix:
            return object_type
    return None
