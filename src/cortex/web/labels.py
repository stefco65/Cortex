"""Polskie nazwy wartości słownikowych pokazywane w panelu (w bazie zostają klucze)."""

from __future__ import annotations

from cortex.config import CUSTOM_PREFIX

ENTITY_TYPES = {
    "person": "osoba",
    "project": "projekt",
    "repository": "repozytorium",
    "resource": "zasób",
    "environment": "środowisko",
    "device": "urządzenie",
    "tool": "narzędzie",
    "technology": "technologia",
    "organization": "organizacja",
    "document": "dokument",
    "topic": "temat",
}

RELATION_TYPES = {
    "uses": "używa",
    "depends_on": "zależy od",
    "part_of": "należy do",
    "owns": "posiada",
    "prefers": "preferuje",
    "runs_on": "działa na",
    "stored_in": "zapisane w",
    "documented_in": "opisane w",
    "replaces": "zastępuje",
    "related_to": "powiązane z",
}

FACT_KINDS = {
    "attribute": "cecha",
    "preference": "preferencja",
    "decision": "decyzja",
    "rule": "zasada",
    "experience": "doświadczenie",
    "state": "stan",
    "note": "notatka",
}

# Nagłówki grup faktów; kolejność słownika to kolejność na stronie.
FACT_GROUPS = {
    "rule": "Zasady",
    "preference": "Preferencje",
    "decision": "Decyzje",
    "state": "Stan",
    "attribute": "Cechy",
    "experience": "Doświadczenia",
    "note": "Notatki",
}

PROVENANCE = {
    "user_confirmed": "potwierdzone",
    "user_stated": "od użytkownika",
    "from_source": "ze źródła",
    "agent_observed": "zauważone przez agenta",
    "model_inferred": "wywnioskowane",
    "hypothesis": "hipoteza",
}

STATUSES = {
    "proposed": "proponowane",
    "active": "aktywne",
    "disputed": "sporne",
    "superseded": "zastąpione",
    "archived": "w archiwum",
    "deleted": "usunięte",
}

SENSITIVITY = {
    "public": "publiczne",
    "normal": "zwykłe",
    "sensitive": "wrażliwe",
    "restricted": "zastrzeżone",
}

CHANGES = {
    "create": "utworzenie",
    "update": "edycja",
    "correct": "korekta",
    "supersede": "zastąpienie",
    "archive": "archiwizacja",
    "restore": "przywrócenie",
    "delete": "usunięcie",
}

# Propozycje, konflikty i przechwytywanie w locie.
WORKFLOW = {
    "new_fact": "nowy fakt",
    "supersede_fact": "zastąpienie faktu",
    "correct_fact": "korekta faktu",
    "archive_fact": "archiwizacja faktu",
    "new_relation": "nowa relacja",
    "pending": "czeka",
    "accepted": "przyjęte",
    "rejected": "odrzucone",
    "duplicate": "duplikat",
    "open": "otwarty",
    "resolved": "rozstrzygnięty",
    "dismissed": "odrzucony",
    "saved": "zapisane",
    "change": "zmiana",
    "dropped": "pominięte",
    "working": "w toku",
    "done": "gotowe",
    "error": "błąd",
    "permanent": "na stałe",
    "long_term": "na miesiące",
    "temporary": "tymczasowe",
}

MODES = {"read": "tylko odczyt", "propose": "przez propozycje", "write": "ograniczony zapis"}

DETAILS = {"brief": "zwięźle", "full": "pełne"}

SECTIONS = {
    "profile": "profil",
    "rules": "zasady",
    "task": "zadanie",
    "entities": "encje",
}

SOURCES = {
    "user_statement": "wypowiedź",
    "conversation": "rozmowa",
    "file": "plik",
    "url": "strona",
    "agent_session": "sesja agenta",
    "import": "import",
}

_ALL = {
    **CHANGES,
    **WORKFLOW,
    **MODES,
    **DETAILS,
    **SECTIONS,
    **SOURCES,
    **ENTITY_TYPES,
    **RELATION_TYPES,
    **FACT_KINDS,
    **PROVENANCE,
    **STATUSES,
    **SENSITIVITY,
}


def label(value: object) -> str:
    """Nazwa po polsku; typy własne bez prefiksu ``x:``, nieznane wartości bez zmian."""
    key = str(value)
    if key.startswith(CUSTOM_PREFIX):
        return key.removeprefix(CUSTOM_PREFIX).replace("_", " ")
    return _ALL.get(key, key)


def plural(count: int, one: str, few: str, many: str) -> str:
    """Liczba z rzeczownikiem w dobrej formie: 1 fakt, 3 fakty, 12 faktów."""
    if count == 1:
        form = one
    elif count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        form = few
    else:
        form = many
    return f"{count} {form}"
