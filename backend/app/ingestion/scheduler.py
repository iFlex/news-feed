"""Background fetch scheduler: a ticking thread that submits due sources to a thread pool."""

from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from sqlalchemy import select

from app.db import SessionLocal
from app.http import make_client
from app.ingestion.fetcher import fetch_source
from app.models import Source
from app.util import utcnow

log = logging.getLogger(__name__)

MIN_REFRESH_MINUTES = 5
MAX_BACKOFF_FACTOR = 8


class FetchScheduler:
    def __init__(self, tick_seconds: int = 60, workers: int = 4) -> None:
        self.tick_seconds = tick_seconds
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="fetch")
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._in_flight: set[int] = set()

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="fetch-scheduler", daemon=True)
        self._thread.start()
        log.info("fetch scheduler started (tick=%ss)", self.tick_seconds)

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.enqueue_due()
            except Exception:  # noqa: BLE001
                log.exception("scheduler tick failed")
            self._stop.wait(self.tick_seconds)

    def enqueue_due(self) -> None:
        with SessionLocal() as db:
            rows = db.execute(
                select(Source.id, Source.last_fetched_at, Source.refresh_minutes, Source.error_count).where(
                    Source.enabled.is_(True)
                )
            ).all()
        now = utcnow()
        for source_id, last_fetched, refresh, errors in rows:
            backoff = min(2 ** min(errors, 3), MAX_BACKOFF_FACTOR)
            interval = timedelta(minutes=max(refresh, MIN_REFRESH_MINUTES) * backoff)
            if last_fetched is None or now - last_fetched >= interval:
                self.submit(source_id)

    def submit(self, source_id: int) -> bool:
        """Queue a fetch now. Returns False if one is already running for this source."""
        with self._lock:
            if source_id in self._in_flight or self._stop.is_set():
                return False
            self._in_flight.add(source_id)
        self._pool.submit(self._fetch, source_id)
        return True

    def _fetch(self, source_id: int) -> None:
        try:
            with make_client() as client:
                fetch_source(source_id, client)
        except Exception:  # noqa: BLE001
            log.exception("unexpected error fetching source %s", source_id)
        finally:
            with self._lock:
                self._in_flight.discard(source_id)
