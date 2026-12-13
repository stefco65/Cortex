"""Deduplikacja semantyczna (opcjonalny dodatek, ADR 0007).

Lokalny model embeddingów (domyślnie wielojęzyczny ``paraphrase-multilingual-MiniLM-L12-v2``
w wersji ONNX przez ``fastembed``, bez PyTorcha) zamienia treść faktu na wektor. Wektory leżą
w tabeli ``embeddings`` tej samej bazy SQLite; podobieństwo to iloczyn skalarny
znormalizowanych wektorów liczony w numpy (dla osobistej pamięci to milisekundy).

Dodatek jest wyłączony, dopóki użytkownik nie zbuduje indeksu (``cortex semantic index``).
Każdy błąd (brak pakietu, brak modelu) oznacza powrót do samej deduplikacji leksykalnej:
zapis przez agentów nigdy nie zależy od modelu.
"""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from cortex.config import Config, home_dir
from cortex.models import Fact

if TYPE_CHECKING:
    from cortex.store.base import MemoryStore

log = logging.getLogger("cortex.semantic")

DEFAULT_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
DEFAULT_DUPLICATE = 0.88
DEFAULT_SIMILAR = 0.75
DEFAULT_CANDIDATES = 15
MIN_CANDIDATE = 0.6
BATCH = 64

INSTALL_HINT = (
    "Zainstaluj dodatek: uv sync --extra semantic (albo uv tool install --editable '.[semantic]')."
)


class SemanticError(Exception):
    """Dodatek niedostępny: brak pakietu, modelu albo indeksu."""


class Embedder(Protocol):
    model: str

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


@dataclass(frozen=True)
class SemanticSettings:
    model: str = DEFAULT_MODEL
    duplicate: float = DEFAULT_DUPLICATE
    similar: float = DEFAULT_SIMILAR
    cache_dir: Path | None = None

    @classmethod
    def of(cls, config: Config) -> SemanticSettings:
        raw = config.extra.get("semantic", {})
        data: dict[str, Any] = raw if isinstance(raw, dict) else {}
        cache = data.get("cache_dir") or os.environ.get("CORTEX_MODELS")
        return cls(
            model=str(data.get("model", DEFAULT_MODEL)),
            duplicate=float(data.get("duplicate", DEFAULT_DUPLICATE)),
            similar=float(data.get("similar", data.get("conflict", DEFAULT_SIMILAR))),
            cache_dir=Path(str(cache)).expanduser() if cache else None,
        )

    @property
    def models_dir(self) -> Path:
        return self.cache_dir or home_dir() / "models"


class FastEmbedder:
    """Model ONNX przez ``fastembed``; pobierany przy pierwszym użyciu do ``~/.cortex/models``."""

    def __init__(self, model: str, cache_dir: Path, offline: bool = False) -> None:
        try:
            from fastembed import TextEmbedding
        except ImportError as exc:
            raise SemanticError(f"Brak pakietu fastembed. {INSTALL_HINT}") from exc
        self.model = model
        try:
            self._impl = TextEmbedding(
                model_name=model, cache_dir=str(cache_dir), local_files_only=offline
            )
        except Exception as exc:  # brak sieci, nieznany model, uszkodzony plik
            raise SemanticError(f"Nie udało się wczytać modelu {model!r}: {exc}") from exc

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [list(map(float, v)) for v in self._impl.embed(list(texts), batch_size=BATCH)]


EmbedderFactory = Callable[[SemanticSettings, bool], Embedder]


def _default_factory(settings: SemanticSettings, offline: bool) -> Embedder:
    return FastEmbedder(settings.model, settings.models_dir, offline)


_factory: EmbedderFactory = _default_factory
_cache: dict[str, Embedder] = {}
_lock = threading.Lock()


def set_embedder_factory(factory: EmbedderFactory | None) -> None:
    """Podmienia źródło modeli (testy, inne biblioteki). ``None`` przywraca fastembed."""
    global _factory
    with _lock:
        _factory = factory or _default_factory
        _cache.clear()


def load_embedder(settings: SemanticSettings, offline: bool = True) -> Embedder:
    """Model z pamięci procesu albo wczytany; ``offline`` nie pobiera niczego z sieci."""
    with _lock:
        if settings.model not in _cache:
            _cache[settings.model] = _factory(settings, offline)
        return _cache[settings.model]


def _pack(vector: Sequence[float]) -> tuple[bytes, int]:
    import numpy as np

    array = np.asarray(vector, dtype=np.float32)
    norm = float(np.linalg.norm(array))
    if norm > 0:
        array = array / norm
    return array.tobytes(), int(array.shape[0])


@dataclass(frozen=True)
class SemanticMatch:
    fact_id: str
    score: float


class SemanticIndex:
    """Wektory faktów w magazynie i wyszukiwanie najbliższych sąsiadów."""

    def __init__(self, store: MemoryStore, settings: SemanticSettings, embedder: Embedder):
        self.store = store
        self.settings = settings
        self.embedder = embedder

    @classmethod
    def open(cls, store: MemoryStore, config: Config) -> SemanticIndex | None:
        """Indeks, jeśli użytkownik go zbudował i model da się wczytać lokalnie; inaczej None."""
        settings = SemanticSettings.of(config)
        try:
            if not store.embedding_stats().get(settings.model):
                return None
            return cls(store, settings, load_embedder(settings, offline=True))
        except SemanticError as exc:
            log.warning("Deduplikacja semantyczna wyłączona: %s", exc)
        except Exception:  # pragma: no cover - nigdy nie psujemy zapisu
            log.exception("Deduplikacja semantyczna wyłączona przez błąd")
        return None

    @classmethod
    def build(cls, store: MemoryStore, config: Config, download: bool = True) -> SemanticIndex:
        settings = SemanticSettings.of(config)
        return cls(store, settings, load_embedder(settings, offline=not download))

    def sync(self, limit: int = 10_000) -> int:
        """Liczy wektory brakujące i nieaktualne, usuwa wektory nieaktywnych faktów."""
        self.store.prune_embeddings()
        stale = self.store.stale_embeddings(self.settings.model, limit)
        for start in range(0, len(stale), BATCH):
            chunk: list[Fact] = stale[start : start + BATCH]
            vectors = self.embedder.embed([f.content for f in chunk])
            with self.store.transaction():
                for fact, vector in zip(chunk, vectors, strict=True):
                    data, dim = _pack(vector)
                    self.store.put_embedding(fact.id, self.settings.model, fact.version, data, dim)
        return len(stale)

    def nearest(
        self,
        text: str,
        limit: int = DEFAULT_CANDIDATES,
        min_score: float = MIN_CANDIDATE,
    ) -> list[SemanticMatch]:
        """Fakty najbardziej podobne znaczeniowo do ``text`` (po dociągnięciu indeksu)."""
        import numpy as np

        self.sync()
        rows = self.store.list_embeddings(self.settings.model)
        if not rows:
            return []
        query, dim = _pack(self.embedder.embed([text])[0])
        q = np.frombuffer(query, dtype=np.float32)
        ids = [r[0] for r in rows]
        flat = np.frombuffer(b"".join(r[1] for r in rows), dtype=np.float32)
        matrix = flat.reshape(len(rows), -1)
        if matrix.shape[1] != dim:
            raise SemanticError("Wymiar wektorów nie pasuje do modelu; przebuduj indeks.")
        scores = matrix @ q
        order = np.argsort(-scores)[:limit]
        return [
            SemanticMatch(ids[i], round(float(scores[i]), 3))
            for i in order
            if float(scores[i]) >= min_score
        ]
