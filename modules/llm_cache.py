"""
Content-addressed cache for LLM answers (after Ontology Anything's BLAKE3 cache; this one uses SHA-256).

The key is a hash of the endpoint, the system prompt, the user prompt and max_tokens, so running enrichment again
on a model and documents that did not change costs no serving-endpoint call. Answers live in memory and, when the
folder is writable, as one small JSON file per answer, so they also survive an app restart.

The same files are a recording: copy the folder next to your tests, set LLM_CACHE_DIR to it and LLM_REPLAY_ONLY=1,
and enrichment replays the recorded answers with no endpoint (a missing answer raises instead of calling out).

Environment:
  LLM_CACHE         "off" turns the cache off (default on)
  LLM_CACHE_DIR     folder for the answer files (default: <temp>/ontology-studio-llm-cache)
  LLM_REPLAY_ONLY   "1": never call the endpoint; a missing answer raises CacheMiss
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

_MEM: dict[str, str] = {}
STATS = {"hits": 0, "misses": 0}


class CacheMiss(RuntimeError):
    """LLM_REPLAY_ONLY is set and no recorded answer matches the prompt."""


def enabled() -> bool:
    return os.getenv("LLM_CACHE", "on").lower() not in ("off", "0", "false", "no")


def replay_only() -> bool:
    return os.getenv("LLM_REPLAY_ONLY", "").lower() in ("1", "true", "yes", "on")


def folder() -> Path:
    return Path(os.getenv("LLM_CACHE_DIR") or Path(tempfile.gettempdir()) / "ontology-studio-llm-cache")


def key(endpoint: str, system: str, user: str, max_tokens: int) -> str:
    h = hashlib.sha256()
    for part in (endpoint, str(max_tokens), system, user):
        h.update(part.encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


def get(k: str) -> str | None:
    if k in _MEM:
        return _MEM[k]
    f = folder() / f"{k}.json"
    try:
        val = json.loads(f.read_text(encoding="utf-8"))["response"]
    except (OSError, ValueError, KeyError):
        return None
    _MEM[k] = val
    return val


def put(k: str, response: str, endpoint: str = "") -> None:
    _MEM[k] = response
    try:
        d = folder()
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{k}.json").write_text(json.dumps({"endpoint": endpoint, "response": response}), encoding="utf-8")
    except OSError:
        pass                                   # read-only disk: memory only


def cached_call(endpoint: str, system: str, user: str, max_tokens: int, call) -> str:
    """Answer from the cache, or `call()` and store its answer."""
    if not enabled() and not replay_only():
        return call()
    k = key(endpoint, system, user, max_tokens)
    hit = get(k)
    if hit is not None:
        STATS["hits"] += 1
        return hit
    if replay_only():
        raise CacheMiss(f"No recorded LLM answer for this prompt (key {k[:12]}) in {folder()}")
    STATS["misses"] += 1
    out = call()
    put(k, out, endpoint)
    return out


def clear(memory_only: bool = False) -> int:
    """Forget cached answers. Returns how many files were removed."""
    _MEM.clear()
    if memory_only:
        return 0
    n = 0
    for f in folder().glob("*.json"):
        try:
            f.unlink()
            n += 1
        except OSError:
            pass
    return n


def size() -> int:
    try:
        return sum(1 for _ in folder().glob("*.json"))
    except OSError:
        return len(_MEM)
