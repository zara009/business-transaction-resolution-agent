"""Thread-safe event-triggered and periodic background proactive reconciliation scheduler."""

from __future__ import annotations

import threading
import time
from typing import Optional

from app.intelligence.scanner import run_proactive_scan

_scan_lock = threading.Lock()
_scheduler_thread: Optional[threading.Thread] = None
_stop_event = threading.Event()


def run_serialized_scan(trigger: str = "manual") -> dict:
    """Execute proactive scan serialized by a module lock so SQLite writes never collide."""
    with _scan_lock:
        return run_proactive_scan(trigger=trigger)


def trigger_background_scan(trigger: str = "mutation") -> None:
    """Kick off a non-blocking background proactive scan after uploads or record mutations."""
    t = threading.Thread(target=run_serialized_scan, args=(trigger,), daemon=True)
    t.start()


def start_periodic_scheduler(interval_seconds: int = 90) -> None:
    """Start a lightweight background daemon running periodic proactive scans (idempotent start)."""
    global _scheduler_thread
    if _scheduler_thread is not None and _scheduler_thread.is_alive():
        return
    _stop_event.clear()

    def _loop() -> None:
        while not _stop_event.wait(timeout=max(15, interval_seconds)):
            try:
                run_serialized_scan(trigger="scheduled")
            except Exception:
                pass

    _scheduler_thread = threading.Thread(target=_loop, daemon=True, name="proactive-intel-scheduler")
    _scheduler_thread.start()


def stop_periodic_scheduler() -> None:
    _stop_event.set()
