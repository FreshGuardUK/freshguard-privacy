"""Background scheduling and scan execution.

* A bounded thread pool runs scans (manual and scheduled) without blocking the API.
* APScheduler runs a lightweight "dispatch" job every few minutes that queues any
  enabled source whose ``next_scan_at`` is due. Schedule state lives in the
  database, so restarts lose nothing and missed scans run on the next dispatch.
* A weekly comprehensive job re-scans every enabled source without conditional
  requests (guards against servers that wrongly answer 304).
* Scheduled scans can be paused globally via the ``scheduling`` app setting.
"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import Future, ThreadPoolExecutor

from sqlalchemy import or_, select

from wmi.config import get_settings
from wmi.db import session_scope, utcnow
from wmi.models import AppSetting, Source
from wmi.monitor.scanner import ScanOutcome, is_running, scan_source

log = logging.getLogger(__name__)


class ScanExecutor:
    def __init__(self, workers: int = 2) -> None:
        self._pool = ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="wmi-scan")
        self._queued: set[int] = set()
        self._lock = threading.Lock()

    def submit(self, source_id: int, trigger: str = "manual", force_full: bool = False) -> bool:
        """Queue a scan. Returns False if this source is already queued or running."""
        with self._lock:
            if source_id in self._queued or is_running(source_id):
                return False
            self._queued.add(source_id)
        fut = self._pool.submit(self._run, source_id, trigger, force_full)
        fut.add_done_callback(lambda _f, sid=source_id: self._done(sid))
        return True

    def _run(self, source_id: int, trigger: str, force_full: bool) -> ScanOutcome:
        try:
            return scan_source(source_id, trigger=trigger, force_full=force_full)
        except Exception:  # pragma: no cover - logged, never propagates to the pool
            log.exception("Scan of source %s crashed", source_id)
            raise

    def _done(self, source_id: int) -> None:
        with self._lock:
            self._queued.discard(source_id)

    def queued(self) -> list[int]:
        with self._lock:
            return sorted(self._queued)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


def scheduling_enabled() -> bool:
    with session_scope() as s:
        row = s.get(AppSetting, "scheduling")
        return bool((row.value if row else {}).get("enabled", True))


def due_source_ids() -> list[int]:
    now = utcnow()
    with session_scope() as s:
        rows = s.scalars(
            select(Source.id).where(
                Source.enabled.is_(True),
                or_(Source.next_scan_at.is_(None), Source.next_scan_at <= now),
            ).order_by(Source.next_scan_at.is_(None).desc(), Source.next_scan_at)
        ).all()
        return list(rows)


def all_enabled_source_ids() -> list[int]:
    with session_scope() as s:
        return list(s.scalars(select(Source.id).where(Source.enabled.is_(True))).all())


class MonitorScheduler:
    def __init__(self, executor: ScanExecutor) -> None:
        self.executor = executor
        self._scheduler = None

    def dispatch_due(self) -> list[int]:
        if not scheduling_enabled():
            return []
        queued = [sid for sid in due_source_ids() if self.executor.submit(sid, trigger="scheduled")]
        if queued:
            log.info("Scheduled scans queued for sources %s", queued)
        return queued

    def weekly_comprehensive(self) -> list[int]:
        if not scheduling_enabled():
            return []
        return [sid for sid in all_enabled_source_ids() if self.executor.submit(sid, trigger="weekly", force_full=True)]

    def start(self) -> None:
        from apscheduler.schedulers.background import BackgroundScheduler
        from apscheduler.triggers.cron import CronTrigger
        from apscheduler.triggers.interval import IntervalTrigger

        settings = get_settings()
        sched = BackgroundScheduler(job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 3600})
        sched.add_job(self.dispatch_due, IntervalTrigger(minutes=settings.scheduler_dispatch_minutes),
                      id="dispatch_due", name="Queue due source scans")
        sched.add_job(self.weekly_comprehensive, CronTrigger(day_of_week="sun", hour=3, minute=17),
                      id="weekly_comprehensive", name="Weekly comprehensive scan")
        sched.start()
        self._scheduler = sched
        log.info("Scheduler started (dispatch every %s min, weekly comprehensive scan Sundays 03:17)",
                 settings.scheduler_dispatch_minutes)

    def jobs(self) -> list[dict]:
        if self._scheduler is None:
            return []
        return [{"id": j.id, "name": j.name, "next_run_at": j.next_run_time.isoformat() if j.next_run_time else None}
                for j in self._scheduler.get_jobs()]

    @property
    def running(self) -> bool:
        return bool(self._scheduler and self._scheduler.running)

    def shutdown(self) -> None:
        if self._scheduler is not None:
            self._scheduler.shutdown(wait=False)
            self._scheduler = None
