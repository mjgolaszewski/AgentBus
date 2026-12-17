"""Bounded process-local observations from the existing delivery task, never probes."""
from __future__ import annotations

import threading
import time


class WorkerObservations:
    """No durable authority: a completed cycle does not prove message delivery."""
    def __init__(self):
        self._lock = threading.Lock()
        self._poll_reports: dict[str, tuple[float, tuple[int, ...]]] = {}
        self._rows: dict[str, dict] = {name: {'state': 'not_started', 'last_attempt_at': None,
                            'last_completed_at': None, 'last_error_at': None, 'error': None}
                      for name in ('task', 'delivery', 'federation')}

    def mark(self, name, state, *, completed=False, error=None):
        with self._lock:
            row = self._rows[name]
            row['state'] = state
            if state == 'running':
                row['last_attempt_at'] = time.time()
            if completed:
                row['last_completed_at'] = time.time()
                row['error'] = None
            if error is not None:
                row['last_error_at'] = time.time()
                row['error'] = error  # Callers supply fixed codes, never exception text.

    def report_poll(self, session_id, raw):
        """Latest advisory client counters per authenticated session, never cumulative retries."""
        if not raw or len(raw) > 107:
            return
        fields = raw.split(",")
        if len(fields) != 6 or any(not f.isascii() or not f.isdecimal() or len(f) > 16 for f in fields):
            return
        counts = tuple(map(int, fields))
        if counts[1] > counts[0]:
            return
        with self._lock:
            self._poll_reports.pop(session_id, None)
            if len(self._poll_reports) >= 1024:
                self._poll_reports.pop(next(iter(self._poll_reports)))
            self._poll_reports[session_id] = time.monotonic(), counts

    def poll_summary(self):
        with self._lock:
            cutoff = time.monotonic() - 180
            recent = [counts for stamp, counts in self._poll_reports.values() if stamp >= cutoff]
        if not recent:
            return None
        keys = ("checks", "empty", "suppressed", "duplicates", "messages", "bytes")
        return {"sessions": len(recent), **dict(zip(keys, map(sum, zip(*recent))))}

    def snapshot(self):
        with self._lock:
            return {name: dict(row) for name, row in self._rows.items()}

    def finish_task(self, *, failed=False):
        """Atomically retire active cycle claims with their actual task owner."""
        with self._lock:
            instant = time.time()
            task = self._rows['task']
            task['state'] = 'failed' if failed else 'stopped'
            if failed:
                task.update(error='unexpected_task_failure', last_error_at=instant)
            for name in ('delivery','federation'):
                row = self._rows[name]
                if row['state'] == 'running':
                    row.update(state='failed' if failed else 'interrupted', last_error_at=instant,
                               error='unexpected_cycle_failure' if failed else 'cycle_interrupted')
                elif row['state'] in {'waiting','backoff','degraded'}:
                    row['state'] = 'stopped'
