"""Identyfikatory: ULID z prefiksem typu obiektu (np. ``ent_01J...``)."""

from __future__ import annotations

import os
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
}


def ulid(timestamp_ms: int | None = None) -> str:
    """Zwraca 26-znakowy ULID: 48 bitów czasu w ms + 80 bitów losowych."""
    ts = int(time.time() * 1000) if timestamp_ms is None else timestamp_ms
    value = (ts << 80) | int.from_bytes(os.urandom(10), "big")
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
