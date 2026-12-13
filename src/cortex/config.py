"""Konfiguracja: ścieżka bazy i słowniki typów (ARCHITECTURE.md §3.1, D-1, D-3)."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_ENTITY_TYPES = (
    "person",
    "project",
    "repository",
    "resource",
    "environment",
    "device",
    "tool",
    "technology",
    "organization",
    "document",
    "topic",
)

DEFAULT_RELATION_TYPES = (
    "uses",
    "depends_on",
    "part_of",
    "owns",
    "prefers",
    "runs_on",
    "stored_in",
    "documented_in",
    "replaces",
    "related_to",
)

CUSTOM_PREFIX = "x:"


def home_dir() -> Path:
    return Path(os.environ.get("CORTEX_HOME", Path.home() / ".cortex"))


@dataclass(frozen=True)
class Config:
    db_path: Path
    entity_types: tuple[str, ...] = DEFAULT_ENTITY_TYPES
    relation_types: tuple[str, ...] = DEFAULT_RELATION_TYPES
    extra: dict[str, object] = field(default_factory=dict)

    def check_entity_type(self, value: str) -> str:
        return _check_vocab(value, self.entity_types, "encji")

    def check_relation_type(self, value: str) -> str:
        return _check_vocab(value, self.relation_types, "relacji")


def _check_vocab(value: str, allowed: tuple[str, ...], label: str) -> str:
    if value in allowed or (value.startswith(CUSTOM_PREFIX) and len(value) > len(CUSTOM_PREFIX)):
        return value
    raise ValueError(
        f"Nieznany typ {label} {value!r}. Dozwolone: {', '.join(allowed)} "
        f"albo własny z prefiksem {CUSTOM_PREFIX!r}."
    )


def load_config(db_path: str | Path | None = None, config_path: Path | None = None) -> Config:
    """Ładuje konfigurację. Kolejność dla bazy: argument, ``CORTEX_DB``, plik, domyślna."""
    path = config_path or home_dir() / "config.toml"
    data: dict[str, object] = {}
    if path.exists():
        with path.open("rb") as handle:
            data = tomllib.load(handle)

    vocab = data.get("vocabulary", {})
    if not isinstance(vocab, dict):
        raise ValueError("Sekcja [vocabulary] w config.toml musi być tabelą.")

    chosen = db_path or os.environ.get("CORTEX_DB") or data.get("db_path")
    resolved = Path(str(chosen)).expanduser() if chosen else home_dir() / "cortex.db"

    return Config(
        db_path=resolved,
        entity_types=_extend(DEFAULT_ENTITY_TYPES, vocab.get("entity_types")),
        relation_types=_extend(DEFAULT_RELATION_TYPES, vocab.get("relation_types")),
        extra={k: v for k, v in data.items() if k not in {"vocabulary", "db_path"}},
    )


def _extend(base: tuple[str, ...], extra: object) -> tuple[str, ...]:
    if extra is None:
        return base
    if not isinstance(extra, list) or not all(isinstance(x, str) for x in extra):
        raise ValueError("Typy w [vocabulary] muszą być listą napisów.")
    return base + tuple(x for x in extra if x not in base)
