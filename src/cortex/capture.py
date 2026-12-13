"""Wyodrębnianie wiedzy w locie (ADR 0009).

Każda wypowiedź użytkownika (hook ``UserPromptSubmit`` w Claude Code i Codex, ``BeforeAgent``
w Gemini CLI, ``cortex ingest`` albo ``POST /ingest`` serwera HTTP) przechodzi przez:

1. **przechwycenie**: sekrety są od razu zamieniane na ``[SEKRET]``, a tekst trafia do kolejki
   (tabela ``captures``); hook nie czeka na model, więc rozmowa nie zwalnia;
2. **prefiltr** bez modelu: reguły (deklaracje w pierwszej osobie, preferencje, zasady,
   decyzje) i opcjonalnie podobieństwo wektorowe do wzorcowych zdań; zwykłe polecenia
   („napraw ten błąd”) odpadają tutaj, bez kosztu;
3. **ekstraktor**: model (Claude Haiku albo lokalny przez Ollamę) albo reguły offline zwraca
   fakty w ustalonym schemacie: encja, kategoria i cecha (klucz ``body.height``), wartość,
   trwałość, pewność, wrażliwość, cytat;
4. **weryfikacja**: deduplikacja, ta sama cecha z inną wartością = propozycja zastąpienia
   (zmiana), cytat sprawdzany w tekście (inaczej fakt jest tylko wnioskiem modelu);
5. **decyzja**: bezpieczne fakty o istniejących encjach zapisują się same, a zasady, decyzje,
   nowe encje, zmiany, sekrety (tylko jako referencja, nigdy wartość) i niepewne wnioski
   czekają w kolejce propozycji.

Po przetworzeniu tekst jest usuwany; zostaje tylko wynik (ile faktów, które id).
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from cortex.chats import (
    _CODE,
    _PATTERNS,
    DEFAULT_LIVE_MODEL,
    DEFAULT_OLLAMA_MODEL,
    DEFAULT_OLLAMA_URL,
    Candidate,
    ChatFormat,
    ClaudeExtractor,
    Conversation,
    ExtractionContext,
    Extractor,
    OllamaExtractor,
    RulesExtractor,
    Turn,
    _is_injected,
    _sentences,
    find_profile,
    resolve_subject,
)
from cortex.config import Config, home_dir
from cortex.governance import (
    GovernanceService,
    ProposalResult,
    detect_secret,
    normalize,
    normalize_key,
    redact_secrets,
)
from cortex.ids import new_id
from cortex.models import (
    Entity,
    FactKind,
    ProposalKind,
    Provenance,
    Sensitivity,
    SourceKind,
    now,
)
from cortex.reader import MemoryReader
from cortex.service import CortexError, MemoryService
from cortex.store.base import MemoryStore

log = logging.getLogger("cortex.capture")

CAPTURE_ACTOR = "agent:capture"
SETTINGS_KEY = "capture"
SECRET_MARK = "[SEKRET]"
MAX_CHARS = 4000  # dłuższe teksty to zwykle wklejone logi, kod, dokumenty
MIN_CHARS = 8
MAX_ATTEMPTS = 3
STALE_AFTER = timedelta(minutes=5)
KEEP_LOG = timedelta(days=30)
SEMANTIC_PASS = 0.6
MIN_KEEP_CONFIDENCE = 0.5

DEFAULT_AUTO_KINDS = (
    FactKind.ATTRIBUTE,
    FactKind.PREFERENCE,
    FactKind.STATE,
    FactKind.EXPERIENCE,
)
"""Rodzaje zapisywane automatycznie. Zasady i decyzje sterują agentami, więc zawsze czekają."""


# ---------------------------------------------------------------------- ustawienia


@dataclass
class CaptureSettings:
    enabled: bool = False
    extractor: str = "claude"  # claude | ollama | rules
    model: str | None = None
    ollama_url: str = DEFAULT_OLLAMA_URL
    auto: bool = True
    auto_kinds: list[str] = field(default_factory=lambda: [k.value for k in DEFAULT_AUTO_KINDS])
    min_confidence: float = 0.8
    profile: str | None = None

    @property
    def model_name(self) -> str | None:
        if self.extractor == "claude":
            return self.model or DEFAULT_LIVE_MODEL
        if self.extractor == "ollama":
            return self.model or DEFAULT_OLLAMA_MODEL
        return None

    @classmethod
    def load(cls, store: MemoryStore, config: Config | None = None) -> CaptureSettings:
        """Domyślne, potem ``[capture]`` z config.toml, potem ustawienia z ``cortex capture``."""
        data: dict[str, Any] = {}
        raw = (config.extra.get("capture") if config else None) or {}
        if isinstance(raw, dict):
            data.update(raw)
        stored = store.get_setting(SETTINGS_KEY)
        if isinstance(stored, dict):
            data.update(stored)
        known = {f for f in cls.__dataclass_fields__}
        settings = cls(**{k: v for k, v in data.items() if k in known})
        settings.validate()
        return settings

    def validate(self) -> None:
        if self.extractor not in ("claude", "ollama", "rules"):
            raise CortexError("Ekstraktor musi mieć wartość claude, ollama albo rules.")
        if not 0 <= float(self.min_confidence) <= 1:
            raise CortexError("min_confidence musi być między 0 a 1.")
        for kind in self.auto_kinds:
            FactKind(kind)

    def save(self, store: MemoryStore) -> None:
        self.validate()
        store.set_setting(SETTINGS_KEY, asdict(self))


# ---------------------------------------------------------------------- prefiltr

_SELF = re.compile(
    r"\b(mam|jestem|mój|moja|moje|mojego|mojej|moim|moich|moją|mieszkam|pracuj[eę]|"
    r"urodzi(łem|łam)|nazywam się|waż[eę]|mierz[eę]|choruj[eę]|cierpi[eę]|nie jem|nie pij[eę]|"
    r"jestem uczulony|jestem uczulona|biegam|trenuj[eę]|ucz[eę] się|studiuj[eę]|znam|"
    r"mówi[eę] po|używam|korzystam|wol[eę]|lubi[eę]|kocham|nienawidz[eę]|mamy|używamy|"
    r"nasz|nasza|nasze|naszego|naszej|zapamiętaj|pamiętaj|"
    r"I am|I'm|I have|I've|my|mine|I live|I work|I was born|I weigh|I prefer|I like|"
    r"I love|I hate|I use|we use|our|remember that)\b",
    re.I,
)
_REMEMBER = re.compile(r"\b(zapamiętaj|pamiętaj|remember)\b", re.I)

PROTOTYPES = (
    "Mam 195 cm wzrostu.",
    "Mieszkam w Krakowie.",
    "Pracuję jako programista w firmie X.",
    "Mam 34 lata.",
    "Wolę krótkie odpowiedzi po polsku.",
    "Jestem uczulony na orzechy.",
    "Mój serwer to Hetzner z 32 GB RAM.",
    "Nasz projekt używa PostgreSQL.",
    "Zawsze pisz testy przed zmianą kodu.",
    "Zdecydowaliśmy, że wdrażamy przez Dockera.",
)


@dataclass
class Verdict:
    passed: bool
    reason: str
    semantic: bool = False  # do sprawdzenia podobieństwem wektorowym w workerze


def prepare(text: str) -> tuple[str, int]:
    """Tekst do kolejki: bez treści wstrzykniętych przez narzędzia i bez sekretów."""
    text = text.strip()
    if _is_injected(text):
        return "", 0
    return redact_secrets(text, SECRET_MARK)


def prefilter(text: str, semantic_available: bool = False) -> Verdict:
    """Tani filtr bez modelu. ``semantic`` = reguły nic nie znalazły, ale warto sprawdzić
    podobieństwo do wzorcowych zdań (gdy działa dodatek semantyczny)."""
    if len(text) < MIN_CHARS:
        return Verdict(False, "za krótki")
    if len(text) > MAX_CHARS:
        return Verdict(False, "długi wklejony tekst")
    if SECRET_MARK in text:
        return Verdict(True, "sekret")
    if _REMEMBER.search(text):
        return Verdict(True, "prośba o zapamiętanie")
    for sentence in _sentences(text):
        if len(sentence.split()) > 80:
            continue
        if _SELF.search(sentence):
            return Verdict(True, "deklaracja w pierwszej osobie")
        if any(p.search(sentence) for _, p in _PATTERNS):
            return Verdict(True, "preferencja, zasada albo decyzja")
    if semantic_available and len(_CODE.sub(" ", text).split()) >= 3:
        return Verdict(False, "brak deklaracji (reguły)", semantic=True)
    return Verdict(False, "brak deklaracji")


def semantic_check(index: Any, text: str) -> bool:
    """Czy któreś zdanie jest znaczeniowo bliskie wzorcowym zdaniom o faktach osobistych."""
    import numpy as np

    sentences = [s for s in _sentences(text) if 3 <= len(s.split()) <= 60][:20]
    if not sentences:
        return False
    vectors = np.array(index.embedder.embed([*PROTOTYPES, *sentences]), dtype=np.float32)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True) + 1e-9
    protos, sents = vectors[: len(PROTOTYPES)], vectors[len(PROTOTYPES) :]
    return bool((sents @ protos.T).max() >= SEMANTIC_PASS)


# ---------------------------------------------------------------------- ekstraktor offline

_NAME = r"([A-ZŁŚŻŹĆŃÓĘĄ][\wąćęłńóśźż-]+(?:\s+[A-ZŁŚŻŹĆŃÓĘĄ][\wąćęłńóśźż-]+)?)"
_PROFILE_RULES: tuple[tuple[str, re.Pattern[str], str, str], ...] = (
    # (klucz, wzorzec z wartością w grupie 1, szablon treści, jednostka)
    (
        "body.height",
        re.compile(r"\bmam\s+(\d{3})\s*cm\s+wzrostu\b", re.I),
        "{p} ma {v} wzrostu.",
        "cm",
    ),
    (
        "body.height",
        re.compile(r"\bwzrost(?:u)?\s*(?:to|:|=|wynosi)?\s*(\d{3})\s*(?:cm)?\b", re.I),
        "{p} ma {v} wzrostu.",
        "cm",
    ),
    ("body.height", re.compile(r"\bmierz[eę]\s+(\d{3})\s*cm\b", re.I), "{p} ma {v} wzrostu.", "cm"),
    (
        "body.height",
        re.compile(r"\bI(?:'m| am)\s+(\d{3})\s*cm(?:\s+tall)?\b", re.I),
        "{p} is {v} tall.",
        "cm",
    ),
    ("body.weight", re.compile(r"\bważ[eę]\s+(\d{2,3})\s*kg\b", re.I), "{p} waży {v}.", "kg"),
    ("identity.age", re.compile(r"\bmam\s+(\d{1,2})\s+lat[a]?\b", re.I), "{p} ma {v} lat.", ""),
    ("location.city", re.compile(r"\b(?i:mieszkam w)\s+" + _NAME), "{p} mieszka w {v}.", ""),
    ("location.city", re.compile(r"\b(?i:I live in)\s+" + _NAME), "{p} lives in {v}.", ""),
    (
        "work.role",
        re.compile(r"\bpracuj[eę] jako\s+([\wąćęłńóśźż -]{3,40}?)(?=[.,;!?]|$)", re.I),
        "{p} pracuje jako {v}.",
        "",
    ),
)


class LiveRulesExtractor:
    """Offline: cechy profilu z wyraźnych zdań („mam wzrost 195”) i reguły importu rozmów."""

    name = "rules"

    def __init__(self) -> None:
        self.general = RulesExtractor()

    def extract(self, conv: Conversation, ctx: ExtractionContext) -> list[Candidate]:
        found: list[Candidate] = []
        seen: set[str] = set()
        for turn in conv.user_turns:
            for key, pattern, template, unit in _PROFILE_RULES:
                match = pattern.search(turn.text)
                if not match or key in seen:
                    continue
                seen.add(key)
                value = match.group(1).strip()
                if unit and not value.endswith(unit):
                    value = f"{value} {unit}"
                found.append(
                    Candidate(
                        template.format(p=ctx.profile, v=value),
                        FactKind.ATTRIBUTE,
                        None,
                        evidence=match.group(0),
                        key=key,
                        category=key.split(".")[0],
                        value=value,
                        confidence=0.9,
                    )
                )
        if not found:
            found = [c for c in self.general.extract(conv, ctx) if SECRET_MARK not in c.content]
            for c in found:
                c.confidence = 0.7  # zdanie użytkownika, ale bez zrozumienia: do przeglądu
        return found


def make_extractor(settings: CaptureSettings, client: Any = None) -> Extractor:
    if settings.extractor == "claude":
        return ClaudeExtractor(settings.model_name or DEFAULT_LIVE_MODEL, client=client)
    if settings.extractor == "ollama":
        return OllamaExtractor(settings.model_name or DEFAULT_OLLAMA_MODEL, settings.ollama_url)
    return LiveRulesExtractor()


# ---------------------------------------------------------------------- kolejka


def _iso(value: datetime) -> str:
    return value.isoformat()


@dataclass
class IngestResult:
    id: str
    status: str  # pending | skipped
    reason: str


def ingest(
    store: MemoryStore,
    text: str,
    client: str = "cli",
    session_id: str | None = None,
    cwd: str | None = None,
    settings: CaptureSettings | None = None,
    config: Config | None = None,
    use_filter: bool = True,
) -> IngestResult:
    """Wrzuca wypowiedź do kolejki (po prefiltrze). Szybkie: bez modelu i bez sieci."""
    settings = settings or CaptureSettings.load(store, config)
    clean, _ = prepare(text)
    semantic_available = bool(store.embedding_stats())
    if not use_filter and clean and len(clean) <= MAX_CHARS * 3:
        verdict = Verdict(True, "bez prefiltra")
    else:
        verdict = prefilter(clean, semantic_available)
    capture_id = new_id("capture")
    queued = verdict.passed or verdict.semantic
    store.add_capture(
        {
            "id": capture_id,
            "received_at": _iso(now()),
            "client": client,
            "session_id": session_id,
            "cwd": cwd,
            "text": clean if queued else None,
            "status": "pending" if queued else "skipped",
            "reason": "semantic" if verdict.semantic else verdict.reason,
        }
    )
    return IngestResult(capture_id, "pending" if queued else "skipped", verdict.reason)


# ---------------------------------------------------------------------- przetwarzanie


@dataclass
class Outcome:
    content: str
    status: str  # saved | proposed | change | duplicate | dropped
    kind: str
    key: str | None = None
    id: str | None = None
    note: str | None = None


@dataclass
class CaptureReport:
    id: str
    status: str
    reason: str | None = None
    outcomes: list[Outcome] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        result: dict[str, int] = {}
        for o in self.outcomes:
            result[o.status] = result.get(o.status, 0) + 1
        return result


def _evidence_in(evidence: str, text: str) -> bool:
    ev = normalize(evidence)
    return len(ev) >= 4 and ev in normalize(text)


class CaptureProcessor:
    """Zamienia przechwyconą wypowiedź na fakty i propozycje."""

    def __init__(
        self,
        store: MemoryStore,
        config: Config,
        settings: CaptureSettings | None = None,
        extractor: Extractor | None = None,
    ) -> None:
        self.store = store
        self.config = config
        self.settings = settings or CaptureSettings.load(store, config)
        self.svc = MemoryService(store, config, actor=CAPTURE_ACTOR)
        self.gov = GovernanceService(self.svc)
        self.reader: MemoryReader = self.gov.reader
        self._extractor = extractor

    @property
    def extractor(self) -> Extractor:
        if self._extractor is None:
            self._extractor = make_extractor(self.settings)
        return self._extractor

    def _context(self, cwd: str | None, profile: Entity) -> ExtractionContext:
        from cortex.hooks import detect_project

        project = detect_project(self.reader, cwd)
        keys = {f.key for f in self.store.list_facts(profile.id, limit=500) if f.key}
        if project is not None:
            keys |= {f.key for f in self.store.list_facts(project.id, limit=500) if f.key}
        known = tuple(e.name for e in self.reader.list_entities(limit=300))
        return ExtractionContext(
            profile.name,
            project.name if project else None,
            known,
            self.config.entity_types,
            tuple(sorted(k for k in keys if k)),
        )

    def process(self, row: dict[str, Any]) -> CaptureReport:
        text = str(row.get("text") or "")
        report = CaptureReport(row["id"], "done")
        if row.get("reason") == "semantic":
            index = self.gov.semantic
            if index is None or not semantic_check(index, text):
                report.status, report.reason = "skipped", "brak deklaracji (wektory)"
                return report
        profile = find_profile(self.reader, self.settings.profile)
        conv = Conversation(
            ChatFormat.LIVE,
            row["id"],
            f"{row.get('client')}:{row.get('session_id') or ''}",
            cwd=row.get("cwd"),
            turns=[Turn("user", text)],
        )
        candidates = self.extractor.extract(conv, self._context(row.get("cwd"), profile))
        if not candidates:
            report.reason = "model nie znalazł trwałych faktów"
        for cand in candidates[:10]:
            report.outcomes.append(self._handle(cand, text, row, profile))
        return report

    # ------------------------------------------------------------------ jeden kandydat

    def _source(self, row: dict[str, Any], cand: Candidate) -> dict[str, Any]:
        return {
            "kind": SourceKind.CONVERSATION.value,
            "title": f"{row.get('client')} (w locie)",
            "uri": f"capture:{row['id']}",
            "excerpt": (cand.evidence or cand.content)[:300],
        }

    def _handle(self, cand: Candidate, text: str, row: dict[str, Any], profile: Entity) -> Outcome:
        content = " ".join(cand.content.replace(SECRET_MARK, "").split())
        out = Outcome(content, "dropped", cand.kind.value, normalize_key(cand.key))
        if cand.confidence < MIN_KEEP_CONFIDENCE:
            out.note = f"niska pewność ({cand.confidence:.2f})"
            return out
        if cand.durability == "temporary":
            out.note = "informacja chwilowa"
            return out
        if not content or detect_secret(content):
            out.note = "treść zawiera sekret"
            return out
        if cand.secret:
            # Nigdy wartość: tylko informacja, że sekret istnieje, i miejsce na referencję.
            content = content.rstrip(".") + " (wartość poza Cortex; dodaj secret_ref)."
            out.content = content
        subject, new_type = resolve_subject(self.gov, profile, cand)
        stated = _evidence_in(cand.evidence, text)
        provenance = Provenance.USER_STATED if stated else Provenance.MODEL_INFERRED
        sensitivity = Sensitivity.SENSITIVE if cand.sensitive else None
        meta = {
            "capture": row["id"],
            "confidence": round(cand.confidence, 2),
            "durability": cand.durability,
            "category": cand.category,
            "value": cand.value,
            "secret": cand.secret or None,
        }
        meta = {k: v for k, v in meta.items() if v is not None}
        reason = f"w locie ({row.get('client')}, {self.extractor.name})"
        source = self._source(row, cand)
        key = out.key
        if new_type is None and key:
            checks = self.gov.check_fact(subject, content, cand.kind, key=key, value=cand.value)
            if checks.exact_duplicate:
                out.status, out.id = "duplicate", checks.exact_duplicate.fact_id
                return out
            if checks.changes:
                old = checks.changes[-1]
                result = self.gov.propose_change(
                    old.fact_id,
                    ProposalKind.SUPERSEDE_FACT,
                    content,
                    reason=f"zmiana wartości {key}: „{old.content}” → „{content}”; {reason}",
                    source=source,
                )
                return self._after(out, result, "change")
        result = self.gov.propose_fact(
            subject,
            content,
            kind=cand.kind,
            provenance=provenance,
            source=source,
            reason=reason,
            new_subject_type=new_type,
            key=key,
            value=cand.value,
            sensitivity=sensitivity,
            meta=meta,
        )
        out = self._after(out, result, "proposed")
        if out.status == "proposed" and self._safe(cand, result, provenance, new_type):
            assert result.proposal_id is not None
            out.id = self.gov.accept(result.proposal_id, note="automatycznie (w locie)")
            out.status = "saved"
        return out

    @staticmethod
    def _after(out: Outcome, result: ProposalResult, status: str) -> Outcome:
        if result.status == "duplicate":
            out.status, out.id = "duplicate", result.duplicate_of
        elif result.status == "already_proposed":
            out.status, out.id, out.note = "duplicate", result.proposal_id, "już w kolejce"
        else:
            out.status, out.id = status, result.proposal_id
        return out

    def _safe(
        self,
        cand: Candidate,
        result: ProposalResult,
        provenance: Provenance,
        new_type: str | None,
    ) -> bool:
        s = self.settings
        return (
            s.auto
            and new_type is None
            and not cand.secret
            and cand.kind.value in s.auto_kinds
            and cand.confidence >= s.min_confidence
            and provenance == Provenance.USER_STATED
            and not result.duplicates
            and not result.possible_conflicts
            and not result.similar
        )

    # ------------------------------------------------------------------ kolejka

    def run(self, limit: int | None = None) -> list[CaptureReport]:
        """Przetwarza kolejkę do końca (albo ``limit`` wpisów)."""
        reports: list[CaptureReport] = []
        while limit is None or len(reports) < limit:
            moment = now()
            row = self.store.claim_capture(_iso(moment), _iso(moment - STALE_AFTER))
            if row is None:
                break
            try:
                report = self.process(row)
            except CortexError as exc:  # np. brak profilu: ponawianie nic nie da
                self.store.finish_capture(row["id"], "error", str(exc)[:300])
                reports.append(CaptureReport(row["id"], "error", str(exc)))
                continue
            except Exception as exc:  # błąd modelu albo sieci: ponowimy, potem porzucamy
                retry = int(row.get("attempts") or 0) + 1 < MAX_ATTEMPTS
                self.store.finish_capture(
                    row["id"],
                    "pending" if retry else "error",
                    f"{type(exc).__name__}: {exc}"[:300],
                    self.settings.extractor,
                    keep_text=retry,
                )
                reports.append(CaptureReport(row["id"], "error", str(exc)))
                if retry:
                    break  # nie męczymy niedziałającego modelu w pętli
                continue
            self.store.finish_capture(
                row["id"],
                report.status,
                report.reason,
                self.extractor.name if report.status == "done" else None,
                {
                    "counts": report.counts(),
                    "items": [asdict(o) for o in report.outcomes],
                },
            )
            reports.append(report)
        self.store.prune_captures(_iso(now() - KEEP_LOG))
        return reports


# ---------------------------------------------------------------------- worker w tle


def _lock_path() -> Path:
    return home_dir() / "capture.lock"


def _worker_alive() -> bool:
    try:
        pid = int(_lock_path().read_text().strip())
    except (OSError, ValueError):
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def spawn_worker(db_path: str | None) -> bool:
    """Uruchamia ``cortex capture run`` w tle (odłączony od hooka), jeśli jeszcze nie działa."""
    if _worker_alive():
        return False
    command = [sys.executable, "-m", "cortex"]
    if db_path:
        command += ["--db", db_path]
    command += ["capture", "run", "--quiet", "--background"]
    subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )
    return True


class WorkerLock:
    """Plik z PID działającego workera; drugi worker kończy się od razu."""

    def __enter__(self) -> bool:
        path = _lock_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        if _worker_alive():
            self.owned = False
            return False
        path.write_text(str(os.getpid()))
        self.owned = True
        return True

    def __exit__(self, *exc: object) -> None:
        if getattr(self, "owned", False):
            with contextlib.suppress(OSError):
                _lock_path().unlink()


def run_in_thread(
    factory: Callable[[], tuple[MemoryStore, Config]],
    on_error: Callable[[Exception], None] | None = None,
) -> threading.Thread:
    """Przetwarza kolejkę w wątku (serwer HTTP, panel): własne połączenie z bazą."""

    def work() -> None:
        store, config = factory()
        try:
            CaptureProcessor(store, config).run()
        except Exception as exc:  # pragma: no cover - log, nie przerywamy serwera
            if on_error:
                on_error(exc)
            log.exception("Przetwarzanie kolejki nie powiodło się")
        finally:
            store.close()

    thread = threading.Thread(target=work, name="cortex-capture", daemon=True)
    thread.start()
    return thread


def today_start() -> str:
    """Początek dzisiejszego dnia w czasie lokalnym, jako ISO w UTC."""
    local = datetime.now().astimezone()
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(UTC).isoformat()


def summarize(captures: Sequence[dict[str, Any]]) -> dict[str, int]:
    totals = {"captured": len(captures), "skipped": 0, "pending": 0, "errors": 0}
    for row in captures:
        status = row["status"]
        if status == "skipped":
            totals["skipped"] += 1
        elif status in ("pending", "working"):
            totals["pending"] += 1
        elif status == "error":
            totals["errors"] += 1
        for name, count in (row.get("result") or {}).get("counts", {}).items():
            totals[name] = totals.get(name, 0) + int(count)
    return totals


def wait_for(store: MemoryStore, capture_id: str, timeout: float = 30.0) -> dict[str, Any] | None:
    """Czeka, aż wpis zostanie przetworzony (dla ``cortex ingest --wait`` z innym workerem)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for row in store.list_captures(limit=200):
            if row["id"] == capture_id and row["status"] not in ("pending", "working"):
                return row
        time.sleep(0.3)
    return None
