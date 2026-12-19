"""One sqlite score cache for everything (calibrate, sweep, serve).

Keyed (model_id, sha256(text)) — model_id encodes checkpoint identity and
max_length (e.g. "desklib@v1.01/768", "lora-2026-07-15-a/768") so a
fine-tune never collides with baseline scores. Replaces the two JSON caches
the JS/Python split maintained (.classify-cache.json, .scores-cache.json).
"""

import hashlib
import sqlite3
import threading

from . import config


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class ScoreCache:
    def __init__(self, path=None):
        path = path or config.CACHE_DB
        path.parent.mkdir(parents=True, exist_ok=True)
        # Callers hop threads (asyncio.to_thread in sweeps); serialize access
        # ourselves instead of relying on sqlite's same-thread check.
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS scores ("
            " model_id TEXT NOT NULL, sha256 TEXT NOT NULL, p REAL NOT NULL,"
            " PRIMARY KEY (model_id, sha256))"
        )

    def get(self, model_id: str, text: str) -> float | None:
        with self._lock:
            row = self._db.execute(
                "SELECT p FROM scores WHERE model_id = ? AND sha256 = ?",
                (model_id, text_hash(text)),
            ).fetchone()
        return row[0] if row else None

    def put_many(self, model_id: str, pairs: list[tuple[str, float]]):
        with self._lock:
            self._db.executemany(
                "INSERT OR REPLACE INTO scores VALUES (?, ?, ?)",
                [(model_id, text_hash(t), p) for t, p in pairs],
            )
            self._db.commit()

    def close(self):
        with self._lock:
            self._db.close()


def cached_scores(scorer, texts: list[str], cache: ScoreCache | None = None) -> list[float]:
    """p(AI) per text: from the cache where known, otherwise scored in one
    batch, rounded to 4dp and stored."""
    ps = [cache.get(scorer.model_id, t) if cache else None for t in texts]
    todo = [i for i, p in enumerate(ps) if p is None]
    if todo:
        fresh = scorer.score_batch([texts[i] for i in todo])
        for i, p in zip(todo, fresh):
            ps[i] = round(p, 4)
        if cache:
            cache.put_many(scorer.model_id, [(texts[i], ps[i]) for i in todo])
    return ps
