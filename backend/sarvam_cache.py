"""
Sarvam answers kept on disk. The same request (the same voice clip, the same sentence to translate,
the same name to write in another script) gets the answer Sarvam gave before, without spending a
credit and without waiting. A demo reset doesn't touch it, so every run of the walkthrough after the
first reads the same answers. Only successful answers are kept.

SARVAM_CACHE_PATH sets the file (backend/.cache/sarvam.json by default); empty switches it off.
"""
import hashlib
import json
import os
import threading
from pathlib import Path
from typing import Callable, Any, Optional

_default = Path(__file__).resolve().parent / ".cache" / "sarvam.json"
PATH: Optional[Path] = Path(os.getenv("SARVAM_CACHE_PATH", str(_default))) if os.getenv("SARVAM_CACHE_PATH", str(_default)) else None
_lock = threading.Lock()
_data: Optional[dict] = None
_loaded_from: Optional[Path] = None


# Since the backend started (or the last reset of the counts): answers reused vs real Sarvam calls
_stats = {"hits": 0, "calls": 0, "by_kind": {}}


def counted(kind: str, hit: bool) -> None:
    with _lock:
        _stats["hits" if hit else "calls"] += 1
        k = _stats["by_kind"].setdefault(kind, {"hits": 0, "calls": 0})
        k["hits" if hit else "calls"] += 1


def stats(reset: bool = False) -> dict:
    with _lock:
        out = {"hits": _stats["hits"], "calls": _stats["calls"], "by_kind": {k: dict(v) for k, v in _stats["by_kind"].items()}}
        if reset:
            _stats.update({"hits": 0, "calls": 0, "by_kind": {}})
        return out


def key(*parts: Any) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(p if isinstance(p, bytes) else json.dumps(p, ensure_ascii=False, sort_keys=True).encode())
        h.update(b"\x00")
    return h.hexdigest()


def _load() -> dict:
    global _data, _loaded_from
    if _data is None or _loaded_from != PATH:
        try:
            _data = json.loads(PATH.read_text(encoding="utf-8")) if PATH and PATH.exists() else {}
        except (OSError, ValueError):
            _data = {}
        _loaded_from = PATH
    return _data


def get(k: str) -> Optional[Any]:
    if not PATH:
        return None
    with _lock:
        return _load().get(k)


def put(k: str, value: Any) -> None:
    if not PATH:
        return
    with _lock:
        data = _load()
        data[k] = value
        try:
            PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            tmp.replace(PATH)
        except OSError:
            pass  # kept in memory for this run at least


_asking: dict = {}  # key -> a lock held while that question is with Sarvam


def fetch(kind: str, k: str, call: Callable[[], Any]) -> Any:
    """The saved answer for `k`, or `call()` (a real Sarvam call), saved when it gives one. Asked
    twice at the same moment (two screens, one sentence), the second waits for the first's answer
    instead of paying for its own. An error from `call` is passed on and nothing is saved."""
    kept = get(k)
    if kept:
        counted(kind, True)
        return kept
    with _lock:
        gate = _asking.setdefault(k, threading.Lock())
    with gate:
        kept = get(k)
        if kept:
            counted(kind, True)
            return kept
        counted(kind, False)
        out = call()
        if out:
            put(k, out)
        return out

