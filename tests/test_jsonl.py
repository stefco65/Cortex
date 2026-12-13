from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from cortex.config import Config
from cortex.demo import load_demo
from cortex.governance import GovernanceService
from cortex.jsonl import export_jsonl, import_jsonl
from cortex.models import FactKind
from cortex.service import MemoryService
from cortex.store.sqlite import SqliteStore


def _export(store: SqliteStore) -> list[str]:
    buf = io.StringIO()
    export_jsonl(store, buf)
    return buf.getvalue().splitlines()[1:]  # bez nagłówka z datą


def test_roundtrip_is_identical(svc: MemoryService) -> None:
    load_demo(svc)
    svc.delete(svc.add_fact("Ja", "Do usunięcia.").id)
    gov = GovernanceService(svc)
    gov.propose_fact("Ja", "Lubi herbatę.", kind=FactKind.PREFERENCE)
    gov.report_conflict([svc.list_facts("Ja")[0].id], "test")
    original = _export(svc.store)  # type: ignore[arg-type]

    buf = io.StringIO()
    export_jsonl(svc.store, buf)
    buf.seek(0)
    target = SqliteStore(":memory:")
    count = import_jsonl(target, buf)
    assert count == len(original)
    assert _export(target) == original
    assert any('"kind": "proposal"' in line for line in original)
    assert any('"kind": "conflict"' in line for line in original)

    # Zaimportowana baza działa: wyszukiwanie i graf.
    copy = MemoryService(target, Config(db_path=Path(":memory:")))
    assert copy.search("PostgreSQL")
    assert copy.related("Ja", depth=2)


def test_import_requires_empty_db(svc: MemoryService) -> None:
    svc.add_entity("tool", "X")
    header = json.dumps({"format": "cortex-jsonl", "version": 1})
    with pytest.raises(ValueError, match="pustej"):
        import_jsonl(svc.store, io.StringIO(header + "\n"))


@pytest.mark.parametrize(
    "content",
    [
        "nie json\n",
        '{"format": "inny", "version": 1}\n',
        '{"format": "cortex-jsonl", "version": 9}\n',
    ],
)
def test_import_rejects_bad_header(content: str) -> None:
    with pytest.raises(ValueError):
        import_jsonl(SqliteStore(":memory:"), io.StringIO(content))
