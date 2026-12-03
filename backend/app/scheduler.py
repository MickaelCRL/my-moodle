"""Synchro automatique à chaque heure pleine de 8 h à 22 h (heure de Paris)."""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Callable

from .config import SYNC_HOURS, TZ

log = logging.getLogger(__name__)


def next_sync_time(now: datetime) -> datetime:
    """Prochaine heure pleine (Paris) comprise entre 8 h et 22 h, strictement après `now`."""
    if now.tzinfo is None:
        raise ValueError("now doit avoir un fuseau horaire")
    candidate = now.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    for _ in range(48):
        local = candidate.astimezone(TZ)
        if local.hour in SYNC_HOURS and local.minute == 0:
            return local
        candidate += timedelta(hours=1)
    raise RuntimeError("aucun créneau trouvé")  # pragma: no cover


def in_sync_window(now: datetime) -> bool:
    return now.astimezone(TZ).hour in SYNC_HOURS


class HourlyScheduler:
    def __init__(self, job: Callable[[str], object], clock: Callable[[], datetime] | None = None):
        self.job = job
        self.clock = clock or (lambda: datetime.now(TZ))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.next_run: datetime | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="sync-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.next_run = next_sync_time(self.clock())
            delay = (self.next_run - self.clock()).total_seconds()
            if self._stop.wait(max(1.0, delay)):
                break
            try:
                self.job("auto")
            except Exception:  # la boucle ne doit jamais mourir
                log.exception("Synchro automatique en échec")
