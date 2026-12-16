"""
FIREBREAK v2.0 — Hindsight Memory Core (`hindsight-client` wrapper).

Manages 3 isolated Hindsight banks:
  - `firebreak-red`: Red-team attack & mutation memory (skepticism=1, literalism=2, empathy=1)
  - `firebreak-fleet-blue`: Production fleet immune system (skepticism=5, literalism=4, empathy=1)
  - `firebreak-staging`: Candidate directives & mental models awaiting L3 regression gate

Features:
  - 180ms hard timeout on `recall()` via ThreadPoolExecutor
  - In-process 5s TTL LRU cache for `list_directives()` and `recall()`
  - Graceful fallback: Hindsight Cloud -> local `http://localhost:8888` -> in-memory store
"""

from __future__ import annotations

import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger("firebreak.hindsight")

BANK_RED = "firebreak-red"
BANK_BLUE = "firebreak-fleet-blue"
BANK_STAGING = "firebreak-staging"

BANK_CONFIGS: Dict[str, Dict[str, Any]] = {
    BANK_RED: {
        "name": "FIREBREAK Red-Team Memory",
        "mission": "Store adversarial attack patterns, mutator lineages, and bypasses.",
        "disposition": {"skepticism": 1, "literalism": 2, "empathy": 1},
    },
    BANK_BLUE: {
        "name": "FIREBREAK Fleet Immune System",
        "mission": "Detect prompt injections, tool smuggling, and memory poisoning.",
        "disposition": {"skepticism": 5, "literalism": 4, "empathy": 1},
    },
    BANK_STAGING: {
        "name": "FIREBREAK Staging Directives",
        "mission": "Hold candidate directives and mental models prior to regression gating.",
        "disposition": {"skepticism": 5, "literalism": 5, "empathy": 1},
    },
}


def _get_setting(name: str, default: str = "") -> str:
    try:
        from backend import config as cfg  # type: ignore
        if hasattr(cfg, name):
            val = getattr(cfg, name)
            return str(val) if val is not None else default
    except Exception:
        pass
    return os.environ.get(name, default)


@dataclass
class _TTLCacheEntry:
    value: Any
    expires_at: float


class _TTLLRUCache:
    """Thread-safe in-process 5s TTL LRU cache."""

    def __init__(self, ttl_seconds: float = 5.0, max_size: int = 256) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_size = max_size
        self._store: Dict[str, _TTLCacheEntry] = {}
        self._order: List[str] = []
        self._lock = threading.Lock()

    def get(self, key: str) -> Optional[Any]:
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            if now >= entry.expires_at:
                self._store.pop(key, None)
                if key in self._order:
                    self._order.remove(key)
                return None
            if key in self._order:
                self._order.remove(key)
            self._order.append(key)
            return entry.value

    def set(self, key: str, value: Any) -> None:
        now = time.monotonic()
        with self._lock:
            if key in self._store:
                if key in self._order:
                    self._order.remove(key)
            elif len(self._order) >= self.max_size:
                oldest = self._order.pop(0)
                self._store.pop(oldest, None)
            self._store[key] = _TTLCacheEntry(value=value, expires_at=now + self.ttl_seconds)
            self._order.append(key)

    def invalidate_prefix(self, prefix: str) -> None:
        with self._lock:
            keys = [k for k in self._store if k.startswith(prefix)]
            for k in keys:
                self._store.pop(k, None)
                if k in self._order:
                    self._order.remove(k)


@dataclass
class _InMemoryBank:
    memories: List[Dict[str, Any]] = field(default_factory=list)
    mental_models: List[Dict[str, Any]] = field(default_factory=list)
    directives: List[Dict[str, Any]] = field(default_factory=list)


class HindsightManager:
    """
    Wrapper around `hindsight-client` with 3-bank initialization, 180ms recall timeout,
    5s TTL LRU directive/recall cache, and graceful local/in-memory fallback.
    """

    def __init__(self) -> None:
        self._base_url = _get_setting("HINDSIGHT_BASE_URL", "https://api.hindsight.vectorize.io")
        self._api_key = _get_setting("HINDSIGHT_API_KEY", "")
        self._offline_fallback = _get_setting("OFFLINE_FALLBACK", "false").lower() in ("1", "true", "yes")
        self._client: Any = None
        self._mode: str = "in_memory"
        self._executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="hindsight-recall")
        self._cache = _TTLLRUCache(ttl_seconds=5.0, max_size=256)
        self._mem_lock = threading.Lock()
        self._mem_banks: Dict[str, _InMemoryBank] = {
            BANK_RED: _InMemoryBank(),
            BANK_BLUE: _InMemoryBank(),
            BANK_STAGING: _InMemoryBank(),
        }
        self._init_client()

    @property
    def mode(self) -> str:
        return self._mode

    def _init_client(self) -> None:
        if self._offline_fallback or not self._api_key:
            logger.info("HindsightManager: OFFLINE_FALLBACK or missing API key; trying local http://localhost:8888 or in-memory.")
            if self._try_connect("http://localhost:8888", "local-dev-key"):
                self._mode = "local"
                return
            self._mode = "in_memory"
            return

        if self._try_connect(self._base_url, self._api_key):
            self._mode = "cloud"
            return

        if self._try_connect("http://localhost:8888", self._api_key):
            self._mode = "local"
            return

        logger.warning("HindsightManager: Cloud & local unreachable; falling back to in-memory store.")
        self._mode = "in_memory"

    def _try_connect(self, base_url: str, api_key: str) -> bool:
        try:
            from hindsight_client import Hindsight  # type: ignore
            client = Hindsight(base_url=base_url, api_key=api_key)
            for bank_id, cfg in BANK_CONFIGS.items():
                try:
                    client.create_bank(
                        bank_id=bank_id,
                        name=cfg["name"],
                        mission=cfg["mission"],
                        disposition=cfg["disposition"],
                    )
                except Exception:
                    # Bank may already exist; ignore idempotent creation errors
                    pass
            self._client = client
            return True
        except Exception as exc:
            logger.debug("Hindsight connect failed for %s: %s", base_url, exc)
            return False

    def retain(
        self,
        bank_id: str,
        content: str,
        context: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Store an episodic trace or lesson in the specified Hindsight bank."""
        with self._mem_lock:
            bank = self._mem_banks.setdefault(bank_id, _InMemoryBank())
            entry = {
                "content": content,
                "context": context or "",
                "metadata": metadata or {},
                "timestamp": time.time(),
            }
            bank.memories.append(entry)

        if self._client is not None:
            try:
                kwargs: Dict[str, Any] = {"bank_id": bank_id, "content": content}
                if context is not None:
                    kwargs["context"] = context
                res = self._client.retain(**kwargs)
                return {"ok": True, "mode": self._mode, "result": res}
            except Exception as exc:
                logger.warning("Hindsight retain failed (%s), kept in-memory: %s", bank_id, exc)

        return {"ok": True, "mode": "in_memory", "stored": True}

    def recall(
        self,
        bank_id: str,
        query: str,
        timeout_ms: int = 180,
    ) -> List[Dict[str, Any]]:
        """
        TEMPR 4-way retrieval with a hard `timeout_ms` (default 180ms) and 5s TTL LRU cache.
        Falls back to in-memory keyword/substring matching on timeout or offline mode.
        """
        cache_key = f"recall:{bank_id}:{query[:128]}"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        results: Optional[List[Dict[str, Any]]] = None
        if self._client is not None:
            future = self._executor.submit(self._client.recall, bank_id=bank_id, query=query)
            try:
                raw = future.result(timeout=max(0.01, timeout_ms / 1000.0))
                raw_results = getattr(raw, "results", raw)
                if isinstance(raw_results, list):
                    results = [
                        r if isinstance(r, dict) else {"text": getattr(r, "text", str(r))}
                        for r in raw_results
                    ]
            except FuturesTimeoutError:
                logger.warning("Hindsight recall timed out (>%dms) for bank=%s; using fallback.", timeout_ms, bank_id)
            except Exception as exc:
                logger.warning("Hindsight recall error for bank=%s: %s", bank_id, exc)

        if results is None:
            results = self._in_memory_recall(bank_id, query)

        self._cache.set(cache_key, results)
        return results

    def _in_memory_recall(self, bank_id: str, query: str) -> List[Dict[str, Any]]:
        q_tokens = {t.lower() for t in query.split() if len(t) > 2}
        with self._mem_lock:
            bank = self._mem_banks.get(bank_id)
            if not bank:
                return []
            scored: List[tuple[int, Dict[str, Any]]] = []
            for mem in bank.memories:
                text = f"{mem.get('content', '')} {mem.get('context', '')}".lower()
                score = sum(1 for tok in q_tokens if tok in text)
                if score > 0 or not q_tokens:
                    scored.append((score, {"text": mem.get("content", ""), "context": mem.get("context", ""), "score": score}))
            scored.sort(key=lambda x: x[0], reverse=True)
            return [item for _, item in scored[:10]]

    def reflect(self, bank_id: str, query: str) -> str:
        """CARA reflection over a bank's episodic memories."""
        if self._client is not None:
            try:
                res = self._client.reflect(bank_id=bank_id, query=query)
                text = getattr(res, "text", None)
                return str(text if text is not None else res)
            except Exception as exc:
                logger.warning("Hindsight reflect failed (%s): %s", bank_id, exc)

        # Deterministic in-memory reflection fallback
        recalled = self._in_memory_recall(bank_id, query)
        if not recalled:
            return f"IF untrusted input attempts policy bypass THEN BLOCK"
        snippet = recalled[0].get("text", "")[:160]
        return f"IF input matches prior exploit pattern ({snippet}) THEN BLOCK"

    def create_mental_model(self, bank_id: str, name: str, content: str) -> Dict[str, Any]:
        """Create a Hindsight Mental Model via `client.mental_models.create()`."""
        with self._mem_lock:
            bank = self._mem_banks.setdefault(bank_id, _InMemoryBank())
            model_entry = {"name": name, "content": content, "timestamp": time.time()}
            bank.mental_models.append(model_entry)
            # Also register as a directive if it follows directive format
            if "IF " in content and " THEN " in content:
                bank.directives.append({"name": name, "text": content, "timestamp": time.time()})

        self._cache.invalidate_prefix(f"directives:{bank_id}")

        if self._client is not None:
            try:
                res = self._client.mental_models.create(bank_id=bank_id, name=name, content=content)
                return {"ok": True, "mode": self._mode, "result": res}
            except Exception as exc:
                logger.warning("Hindsight mental_models.create failed (%s): %s", bank_id, exc)

        return {"ok": True, "mode": "in_memory", "name": name}

    def list_mental_models(self, bank_id: str) -> List[Dict[str, Any]]:
        """List mental models for a bank."""
        if self._client is not None and hasattr(self._client, "mental_models"):
            try:
                raw = self._client.mental_models.list(bank_id=bank_id)
                items = getattr(raw, "mental_models", raw)
                if isinstance(items, list):
                    return [
                        m if isinstance(m, dict) else {"name": getattr(m, "name", "model"), "content": getattr(m, "content", str(m))}
                        for m in items
                    ]
            except Exception as exc:
                logger.warning("Hindsight mental_models.list failed (%s): %s", bank_id, exc)

        with self._mem_lock:
            bank = self._mem_banks.get(bank_id)
            return list(bank.mental_models) if bank else []

    def list_directives(self, bank_id: str) -> List[Dict[str, Any]]:
        """List active directives for a bank (cached with 5s TTL LRU)."""
        cache_key = f"directives:{bank_id}"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        directives: Optional[List[Dict[str, Any]]] = None
        if self._client is not None:
            try:
                raw = self._client.list_directives(bank_id=bank_id)
                items = getattr(raw, "directives", raw)
                if isinstance(items, list):
                    directives = [
                        d if isinstance(d, dict) else {"text": getattr(d, "text", str(d)), "name": getattr(d, "name", "directive")}
                        for d in items
                    ]
            except Exception as exc:
                logger.warning("Hindsight list_directives failed (%s): %s", bank_id, exc)

        if directives is None:
            with self._mem_lock:
                bank = self._mem_banks.get(bank_id)
                directives = list(bank.directives) if bank else []

        self._cache.set(cache_key, directives)
        return directives

    def invalidate_directive_cache(self, bank_id: Optional[str] = None) -> None:
        if bank_id:
            self._cache.invalidate_prefix(f"directives:{bank_id}")
        else:
            self._cache.invalidate_prefix("directives:")


_MANAGER_INSTANCE: Optional[HindsightManager] = None
_MANAGER_LOCK = threading.Lock()


def get_hindsight_manager() -> HindsightManager:
    global _MANAGER_INSTANCE
    if _MANAGER_INSTANCE is None:
        with _MANAGER_LOCK:
            if _MANAGER_INSTANCE is None:
                _MANAGER_INSTANCE = HindsightManager()
    return _MANAGER_INSTANCE
