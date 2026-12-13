from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from cortex.config import Config
from cortex.service import MemoryService
from cortex.store.sqlite import SqliteStore


@pytest.fixture
def store() -> Iterator[SqliteStore]:
    s = SqliteStore(":memory:")
    yield s
    s.close()


@pytest.fixture
def svc(store: SqliteStore) -> MemoryService:
    return MemoryService(store, Config(db_path=Path(":memory:")), actor="test")
