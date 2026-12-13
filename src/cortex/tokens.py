"""Szacowanie liczby tokenów (ARCHITECTURE.md §4.1).

Każdy klient liczy tokeny innym tokenizerem, więc dokładna liczba i tak nie istnieje.
Używamy taniej, zachowawczej heurystyki bez zależności i bez pobierania słowników:
tekst polski z diakrytykami w tokenizerach BPE wychodzi zwykle na 2,5–3,5 znaku na token,
angielski na około 4, a identyfikatory (``fct_01J…``) dzielą się na krótkie kawałki.
Wynik jest zawsze oznaczany jako szacunek (``estimated: true``).
"""

from __future__ import annotations

import math
import re

_ID = re.compile(r"\b(?:ent|fct|rel|src|rev|prp|cfl)_[0-9A-Z]{26}\b")
_NON_ASCII = re.compile(r"[^\x00-\x7f]")

CHARS_PER_TOKEN = 3.2
ID_TOKENS = 16


def estimate_tokens(text: str) -> int:
    """Zachowawczy szacunek liczby tokenów dla typowych tokenizerów BPE."""
    if not text:
        return 0
    ids = len(_ID.findall(text))
    rest = _ID.sub("", text)
    # Znaki spoza ASCII (ą, ę, ł…) często kosztują osobny token.
    weighted = len(rest) + 0.5 * len(_NON_ASCII.findall(rest))
    return ids * ID_TOKENS + math.ceil(weighted / CHARS_PER_TOKEN)
