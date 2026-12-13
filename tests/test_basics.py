from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from cortex.config import load_config
from cortex.ids import new_id, object_type_of, ulid
from cortex.models import Entity
from cortex.store.sqlite import SqliteStore


def test_ulid_is_sortable_and_prefixed() -> None:
    assert len(ulid()) == 26
    assert ulid(1_000) < ulid(2_000)
    fid = new_id("fact")
    assert fid.startswith("fct_")
    assert object_type_of(fid) == "fact"
    assert object_type_of("xyz_1") is None


@pytest.mark.parametrize("scope", ["global", "private", "work", "project:cortex", "org:acme-1"])
def test_valid_scopes(scope: str) -> None:
    assert Entity(id="ent_1", type="project", name="x", scope=scope).scope == scope


@pytest.mark.parametrize("scope", ["Global", "project:", "project:A", "team:x", ""])
def test_invalid_scopes(scope: str) -> None:
    with pytest.raises(ValidationError):
        Entity(id="ent_1", type="project", name="x", scope=scope)


def test_migrations_are_idempotent(tmp_path: Path) -> None:
    path = tmp_path / "c.db"
    first = SqliteStore(path)
    first.close()
    again = SqliteStore(path)
    assert again.migrate() == []
    again.close()


def test_config_vocabulary_and_db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text(
        'db_path = "/tmp/x.db"\n[vocabulary]\nentity_types = ["service"]\n', encoding="utf-8"
    )
    monkeypatch.delenv("CORTEX_DB", raising=False)
    config = load_config(config_path=cfg_file)
    assert config.db_path == Path("/tmp/x.db")
    assert config.check_entity_type("service") == "service"
    assert config.check_entity_type("x:custom") == "x:custom"
    with pytest.raises(ValueError):
        config.check_entity_type("unknown")
    monkeypatch.setenv("CORTEX_DB", str(tmp_path / "env.db"))
    assert load_config(config_path=cfg_file).db_path == tmp_path / "env.db"


def test_ids_are_monotonic() -> None:
    from cortex.ids import new_id

    ids = [new_id("proposal") for _ in range(500)]
    assert ids == sorted(ids) and len(set(ids)) == 500
