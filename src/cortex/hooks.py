"""Hooki cyklu życia klientów (etap 6): Claude Code, Codex CLI, Gemini CLI.

Wszystkie trzy klienty uruchamiają polecenie, podają JSON na stdin i czytają JSON ze stdout,
w bardzo podobnym kształcie. ``cortex hook <zdarzenie> --client <klient>`` obsługuje:

* ``session-start``: kontekst orientacyjny i kontekst projektu rozpoznanego po katalogu
  roboczym (ścieżka, zdalne repozytorium git albo nazwa katalogu);
* ``prompt``: krótki kontekst pod treść polecenia, tylko gdy pamięć ma coś trafnego;
* ``stop``: raz na sesję, po dłuższej pracy, prośba do agenta o zgłoszenie trwałych
  ustaleń przez ``remember`` (zapis i tak trafia do kolejki propozycji).

Hook nigdy nie może zepsuć sesji klienta: każdy błąd kończy się pustym wynikiem
i wpisem w ``~/.cortex/hooks.log``.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from cortex.config import home_dir
from cortex.context import ContextBuilder, Detail, Section
from cortex.governance import normalize
from cortex.models import Entity
from cortex.reader import MemoryReader
from cortex.security import Principal, audit

PATH_KEYS = ("path", "paths", "local_path", "local_paths", "dir", "directory", "workdir")
REPO_KEYS = ("repository", "repo", "url", "git_remote", "remote", "repo_url")
PROJECT_TYPES = ("project", "repository")
PROMPT_MIN_SCORE = 0.55
NUDGE_MIN_PROMPTS = 3
NUDGE_MIN_TRANSCRIPT = 40_000  # bajtów, gdy nie liczyliśmy poleceń
STATE_TTL = 7 * 86400


class Client(StrEnum):
    CLAUDE = "claude"
    CODEX = "codex"
    GEMINI = "gemini"


class Event(StrEnum):
    SESSION_START = "session-start"
    PROMPT = "prompt"
    STOP = "stop"


CLIENT_EVENTS: dict[Client, dict[Event, str]] = {
    Client.CLAUDE: {
        Event.SESSION_START: "SessionStart",
        Event.PROMPT: "UserPromptSubmit",
        Event.STOP: "Stop",
    },
    Client.CODEX: {
        Event.SESSION_START: "SessionStart",
        Event.PROMPT: "UserPromptSubmit",
        Event.STOP: "Stop",
    },
    Client.GEMINI: {
        Event.SESSION_START: "SessionStart",
        Event.PROMPT: "BeforeAgent",
        Event.STOP: "AfterAgent",
    },
}

NUDGE = (
    "Zanim skończysz: czy w tej sesji ustaliliśmy coś trwałego, co przyda się w przyszłości "
    "(preferencję, decyzję z uzasadnieniem, zasadę, rozwiązany problem, zmianę stanu projektu)? "
    "Jeśli tak, zgłoś to narzędziem `remember` serwera cortex (jeden fakt = jedno zdanie; "
    "zmiany istniejących faktów przez `update_fact`). Jeśli nie, po prostu zakończ bez "
    "komentarza. Nie zapisuj sekretów ani przebiegu rozmowy."
)


# ---------------------------------------------------------------------- rozpoznanie projektu


def _norm_path(value: str) -> Path | None:
    try:
        return Path(value).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return None


def _norm_remote(url: str) -> str:
    url = url.strip().lower().removesuffix(".git").rstrip("/")
    url = re.sub(r"^(https?://|ssh://|git://)", "", url)
    url = re.sub(r"^[^@/]+@", "", url)  # git@github.com:owner/repo
    return url.replace(":", "/")


def git_remotes(cwd: Path) -> set[str]:
    """Adresy zdalnych repozytoriów z ``.git/config`` (bez uruchamiania gita)."""
    for folder in (cwd, *cwd.parents):
        config = folder / ".git" / "config"
        if config.is_file():
            try:
                text = config.read_text(encoding="utf-8", errors="replace")
            except OSError:
                return set()
            return {_norm_remote(u) for u in re.findall(r"^\s*url\s*=\s*(\S+)", text, re.M)}
    return set()


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [v for v in value if isinstance(v, str)]
    return []


def detect_project(reader: MemoryReader, cwd: str | None) -> Entity | None:
    """Projekt lub repozytorium pasujące do katalogu roboczego.

    Kolejność: najdłuższa pasująca ścieżka z atrybutów, adres zdalnego repozytorium,
    nazwa lub alias równe nazwie katalogu (lub katalogu repozytorium).
    """
    if not cwd:
        return None
    here = _norm_path(cwd)
    if here is None:
        return None
    candidates = [e for t in PROJECT_TYPES for e in reader.list_entities(t, limit=500)]
    best: tuple[int, Entity] | None = None
    for entity in candidates:
        for key in PATH_KEYS:
            for raw in _strings(entity.attributes.get(key)):
                path = _norm_path(raw)
                if path is not None and (here == path or path in here.parents):
                    depth = len(path.parts)
                    if best is None or depth > best[0]:
                        best = (depth, entity)
    if best:
        return best[1]
    remotes = git_remotes(here)
    if remotes:
        for entity in candidates:
            for key in REPO_KEYS:
                if any(_norm_remote(v) in remotes for v in _strings(entity.attributes.get(key))):
                    return entity
    names = {normalize(here.name)}
    for folder in (here, *here.parents):
        if (folder / ".git").exists():
            names.add(normalize(folder.name))
            break
    for entity in candidates:
        if {normalize(n) for n in [entity.name, *entity.aliases]} & names:
            return entity
    return None


# ---------------------------------------------------------------------- stan sesji


@dataclass
class SessionState:
    prompts: int = 0
    nudged: bool = False


def _state_dir() -> Path:
    return home_dir() / "hooks"


def _state_path(session_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", session_id)[:100] or "unknown"
    return _state_dir() / f"{safe}.json"


def load_state(session_id: str | None) -> SessionState:
    if not session_id:
        return SessionState()
    try:
        data = json.loads(_state_path(session_id).read_text())
        return SessionState(int(data.get("prompts", 0)), bool(data.get("nudged", False)))
    except (OSError, ValueError):
        return SessionState()


def save_state(session_id: str | None, state: SessionState) -> None:
    if not session_id:
        return
    folder = _state_dir()
    folder.mkdir(parents=True, exist_ok=True)
    _state_path(session_id).write_text(json.dumps(state.__dict__))
    cutoff = time.time() - STATE_TTL
    for old in folder.glob("*.json"):
        try:
            if old.stat().st_mtime < cutoff:
                old.unlink()
        except OSError:
            pass


# ---------------------------------------------------------------------- obsługa zdarzeń


def context_output(client: Client, event: Event, text: str) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": CLIENT_EVENTS[client][event],
            "additionalContext": text,
        }
    }


def session_start(
    reader: MemoryReader, principal: Principal, data: dict[str, Any], budget: int
) -> str | None:
    project = detect_project(reader, data.get("cwd"))
    builder = ContextBuilder(reader)
    if project is not None:
        task = f"praca w projekcie {project.name}"
        if project.summary:
            task += f": {project.summary}"
        pack = builder.build(task, budget, Detail.NORMAL)
        header = f"Katalog roboczy to projekt {project.name} ({project.id}) w pamięci Cortex.\n"
        text = header + pack.text
    else:
        pack = builder.build(None, budget, Detail.NORMAL)
        text = pack.text
    audit(reader.store, principal, "hook:session-start", [i.object_id for i in pack.items])
    return text if pack.items else None


def prompt(
    reader: MemoryReader, principal: Principal, data: dict[str, Any], budget: int
) -> str | None:
    state = load_state(data.get("session_id"))
    state.prompts += 1
    save_state(data.get("session_id"), state)
    text = str(data.get("prompt") or "").strip()
    if len(text) < 12:
        return None
    pack = ContextBuilder(reader).build(text, budget, Detail.BRIEF)
    relevant = [
        i
        for i in pack.items
        if i.section in (Section.TASK, Section.RULES, Section.DISPUTED)
        and i.score >= PROMPT_MIN_SCORE
    ]
    if not relevant:
        return None
    audit(reader.store, principal, "hook:prompt", [i.object_id for i in pack.items])
    return pack.text


def capture_prompt(
    store: Any, config: Any, client: Client, data: dict[str, Any], db_path: str | None
) -> str | None:
    """Wrzuca polecenie użytkownika do kolejki wyodrębniania wiedzy (ADR 0009), jeśli
    przechwytywanie jest włączone, i budzi worker w tle. Nie czeka na model."""
    from cortex.capture import CaptureSettings, ingest, spawn_worker

    settings = CaptureSettings.load(store, config)
    text = str(data.get("prompt") or "")
    if not settings.enabled or not text.strip():
        return None
    result = ingest(
        store,
        text,
        client=client.value,
        session_id=data.get("session_id"),
        cwd=data.get("cwd"),
        settings=settings,
    )
    if result.status == "pending":
        spawn_worker(db_path)
    return result.status


def should_nudge(data: dict[str, Any]) -> bool:
    if data.get("stop_hook_active"):
        return False
    session_id = data.get("session_id")
    state = load_state(session_id)
    if state.nudged:
        return False
    busy = state.prompts >= NUDGE_MIN_PROMPTS
    if not busy and state.prompts == 0:
        try:
            busy = Path(str(data.get("transcript_path"))).stat().st_size >= NUDGE_MIN_TRANSCRIPT
        except (OSError, ValueError):
            busy = False
    if not busy:
        return False
    state.nudged = True
    save_state(session_id, state)
    return True


def stop_output(client: Client) -> dict[str, Any]:
    decision = "deny" if client == Client.GEMINI else "block"
    return {"decision": decision, "reason": NUDGE}


def log_error(message: str) -> None:
    try:
        path = home_dir() / "hooks.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")
    except OSError:
        pass
