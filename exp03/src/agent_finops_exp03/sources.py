"""Read-only input access: a zip archive or a directory tree, plus the synthetic fixture loader.

Nothing in this module writes to the input. Missing or malformed input is reported with the
concrete path, never silently ignored.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Iterable, List, Optional, Tuple

IMPORT_META_KEYS = ("arrival_virtual_time", "import_batch")  # not part of record identity
EVENT_KINDS = {"model_call_started": "S", "model_call_completed": "C"}


@dataclass(frozen=True)
class Rec:
    """One normalized model-call record. kind: S=local started, C=local completed, L=ledger."""

    kind: str
    exp: str
    variant: str
    call_id: str
    task_id: Optional[str]
    run_id: Optional[str]
    vt: Optional[float]
    arrival: Optional[float]  # None = always visible
    identity: str  # canonical JSON of the record without import metadata
    actual_cost: Any = None
    cost_basis: Optional[str] = None
    origin: str = ""  # file path (and line) for locating the raw row; never used in outputs that must be order-stable


@dataclass
class GroupInput:
    exp: str
    variant: str
    recs: List[Rec] = field(default_factory=list)
    finished_runs: set = field(default_factory=set)
    started_runs: set = field(default_factory=set)
    ledger_ids_sqlite: Optional[List[str]] = None  # model_call_ledger ids from service.sqlite, if readable


@dataclass
class LoadResult:
    groups: Dict[Tuple[str, str], GroupInput] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    missing: List[str] = field(default_factory=list)  # concrete missing paths
    files_used: Dict[str, str] = field(default_factory=dict)  # path -> sha256
    cost_nonnull: int = 0  # ledger rows with a non-null cost/token field
    ledger_rows: int = 0


class Source:
    """A read-only tree of files addressed by posix relative paths."""

    label = ""

    def names(self) -> List[str]:
        raise NotImplementedError

    def read(self, name: str) -> bytes:
        raise NotImplementedError


class ZipSource(Source):
    def __init__(self, path: Path):
        self.path = path
        self.zf = zipfile.ZipFile(path, "r")
        self._names = [n for n in self.zf.namelist() if not n.endswith("/")]
        self.label = str(path)

    def names(self) -> List[str]:
        return sorted(self._names)

    def read(self, name: str) -> bytes:
        return self.zf.read(name)


class DirSource(Source):
    def __init__(self, path: Path):
        self.path = path
        self.label = str(path)
        out = []
        for p in sorted(path.rglob("*")):
            rel = p.relative_to(path)
            if any(part.startswith(".") or part == "__pycache__" for part in rel.parts):
                continue
            if p.is_file() and p.name in ("events.jsonl", "model_calls.jsonl", "service.sqlite"):
                out.append(rel.as_posix())
        self._names = out

    def names(self) -> List[str]:
        return list(self._names)

    def read(self, name: str) -> bytes:
        return (self.path / name).read_bytes()


def open_source(path: Path) -> Source:
    if path.is_dir():
        return DirSource(path)
    if zipfile.is_zipfile(path):
        return ZipSource(path)
    raise ValueError(f"not a directory or zip archive: {path}")


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical(d: Dict[str, Any]) -> str:
    return json.dumps(d, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return v
    return None


def _label(v: Any) -> Optional[str]:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def _parse_jsonl(data: bytes, where: str, warnings: List[str]) -> Iterable[Tuple[int, Dict[str, Any]]]:
    for i, line in enumerate(data.decode("utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            warnings.append(f"{where}:{i}: invalid JSON skipped ({exc.msg})")
            continue
        if not isinstance(obj, dict):
            warnings.append(f"{where}:{i}: JSON value is not an object, skipped")
            continue
        yield i, obj


def _identity(obj: Dict[str, Any]) -> str:
    return canonical({k: v for k, v in obj.items() if k not in IMPORT_META_KEYS})


def _arrival(obj: Dict[str, Any], vt: Optional[float]) -> Optional[float]:
    a = _num(obj.get("arrival_virtual_time"))
    return a if a is not None else vt


def _add_group(res: LoadResult, exp: str, variant: str) -> GroupInput:
    return res.groups.setdefault((exp, variant), GroupInput(exp, variant))


def load_events(res: LoadResult, data: bytes, where: str, path_exp: str, path_variant: str) -> None:
    for i, obj in _parse_jsonl(data, where, res.warnings):
        exp = _label(obj.get("experiment_id")) or path_exp
        variant = _label(obj.get("variant")) or path_variant
        if (exp, variant) != (path_exp, path_variant):
            res.warnings.append(
                f"{where}:{i}: record says ({exp},{variant}) but the file sits under ({path_exp},{path_variant}); record fields used"
            )
        g = _add_group(res, exp, variant)
        et = obj.get("event_type")
        if et == "run_finished" and obj.get("run_id"):
            g.finished_runs.add(obj["run_id"])
        if et == "run_started" and obj.get("run_id"):
            g.started_runs.add(obj["run_id"])
        kind = EVENT_KINDS.get(et)
        if kind is None:
            continue  # events unrelated to model calls are ignored
        cid = _label(obj.get("model_call_id"))
        if cid is None:
            res.warnings.append(f"{where}:{i}: {et} without model_call_id skipped")
            continue
        vt = _num(obj.get("virtual_time"))
        g.recs.append(
            Rec(kind, exp, variant, cid, _label(obj.get("task_id")), _label(obj.get("run_id")), vt,
                _arrival(obj, vt), _identity(obj), origin=f"{where}:{i}")
        )


def load_ledger(res: LoadResult, data: bytes, where: str, path_exp: str, path_variant: str) -> None:
    for i, obj in _parse_jsonl(data, where, res.warnings):
        exp = _label(obj.get("experiment_id")) or path_exp
        variant = _label(obj.get("variant")) or path_variant
        if (exp, variant) != (path_exp, path_variant):
            res.warnings.append(
                f"{where}:{i}: record says ({exp},{variant}) but the file sits under ({path_exp},{path_variant}); record fields used"
            )
        g = _add_group(res, exp, variant)
        cid = _label(obj.get("model_call_id"))
        if cid is None:
            res.warnings.append(f"{where}:{i}: ledger row without model_call_id skipped")
            continue
        res.ledger_rows += 1
        if any(obj.get(k) is not None for k in ("actual_cost", "input_tokens", "output_tokens")):
            res.cost_nonnull += 1
        vt = _num(obj.get("virtual_time"))
        g.recs.append(
            Rec("L", exp, variant, cid, _label(obj.get("task_id")), _label(obj.get("run_id")), vt,
                _arrival(obj, vt), _identity(obj), actual_cost=obj.get("actual_cost"),
                cost_basis=obj.get("cost_basis"), origin=f"{where}:{i}")
        )


def _ledger_ids_from_sqlite(data: bytes, where: str, warnings: List[str]) -> Optional[List[str]]:
    try:
        con = sqlite3.connect(":memory:")
        con.deserialize(data)
        ids = [r[0] for r in con.execute("SELECT model_call_id FROM model_call_ledger ORDER BY model_call_id")]
        con.close()
        return ids
    except Exception as exc:  # noqa: BLE001 - report, do not hide
        warnings.append(f"{where}: cannot read model_call_ledger ({exc})")
        return None


def load_archive(path: Path) -> LoadResult:
    """Load results/<experiment_id>/<variant>/{events,model_calls}.jsonl from a zip or directory."""
    res = LoadResult()
    if not path.exists():
        res.missing.append(str(path))
        return res
    try:
        src = open_source(path)
    except (ValueError, zipfile.BadZipFile, OSError) as exc:
        res.missing.append(f"{path} ({exc})")
        return res
    found: Dict[Tuple[str, str], Dict[str, str]] = {}
    for name in src.names():
        parts = PurePosixPath(name).parts
        if "results" not in parts:
            continue
        idx = len(parts) - 1 - list(reversed(parts)).index("results")
        rest = parts[idx + 1:]
        if len(rest) != 3 or rest[2] not in ("events.jsonl", "model_calls.jsonl", "service.sqlite"):
            continue
        found.setdefault((rest[0], rest[1]), {})[rest[2]] = name
    if not found:
        res.missing.append(f"{path} (no results/<experiment_id>/<variant>/events.jsonl found inside)")
        return res
    for (exp, variant), files in sorted(found.items()):
        for need in ("events.jsonl", "model_calls.jsonl"):
            if need not in files:
                res.missing.append(f"{path}::results/{exp}/{variant}/{need}")
        if "events.jsonl" not in files or "model_calls.jsonl" not in files:
            continue
        for fname, loader in (("events.jsonl", load_events), ("model_calls.jsonl", load_ledger)):
            data = src.read(files[fname])
            res.files_used[f"{files[fname]}"] = sha256_bytes(data)
            loader(res, data, f"{src.label}::{files[fname]}", exp, variant)
        if "service.sqlite" in files:
            data = src.read(files["service.sqlite"])
            res.files_used[files["service.sqlite"]] = sha256_bytes(data)
            ids = _ledger_ids_from_sqlite(data, f"{src.label}::{files['service.sqlite']}", res.warnings)
            _add_group(res, exp, variant).ledger_ids_sqlite = ids
    return res


def load_synthetic_case(case_dir: Path) -> Tuple[LoadResult, Dict[str, Any]]:
    """Load fixtures/synthetic/<case>/<variant>/{events,model_calls}.jsonl and case.json."""
    res = LoadResult()
    cfg: Dict[str, Any] = {}
    cj = case_dir / "case.json"
    if cj.exists():
        cfg = json.loads(cj.read_text(encoding="utf-8"))
    else:
        res.missing.append(str(cj))
    for vdir in sorted(p for p in case_dir.iterdir() if p.is_dir()):
        for fname, loader in (("events.jsonl", load_events), ("model_calls.jsonl", load_ledger)):
            f = vdir / fname
            if not f.exists():
                res.missing.append(str(f))
                continue
            data = f.read_bytes()
            res.files_used[str(f.relative_to(case_dir.parent.parent))] = sha256_bytes(data)
            loader(res, data, str(f), case_dir.name, vdir.name)
    return res, cfg
