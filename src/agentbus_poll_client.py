"""Detached, silent participation worker and disposable local delivery projection."""

from __future__ import annotations

import fcntl
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, TypeVar
from urllib.parse import urlencode

from src.agentbus_client import atomic_json
from src.agentbus_scope_client import scope, scoped_api, verify_projection
from src.agentbus_transport_client import ClientError, api, configuration

T = TypeVar("T")


def next_inbox_interval_values(values, previous_interval_seconds, *, semantic_delta):
    """Client projection of the participation-v2 cadence; no service dependency."""
    raw = [values[key] for key in ('initial_interval_seconds', 'max_interval_seconds')]
    if any(not isinstance(value, (int, float)) or isinstance(value, bool)
           or not math.isfinite(value) or value <= 0 for value in raw):
        raise ValueError('Polling intervals must be finite and positive')
    initial, maximum = map(float, raw)
    if semantic_delta or previous_interval_seconds is None:
        return initial
    return next((min(maximum, initial * step) for step in (1, 2, 4, 8, 12, 16, 24, 32)
                 if min(maximum, initial * step) > previous_interval_seconds), maximum)


def spool_path(profile_path: Path) -> Path:
    return profile_path.with_name(profile_path.name + ".poll.json")


def _spool_lock(profile_path: Path) -> Path:
    return profile_path.with_name(profile_path.name + ".poll.lock")


def _default_spool(profile: dict) -> dict:
    return {**scope(profile), "cursor": int(profile.get("ack_cursor", 0)), "events": []}


def _ack_cursor(profile_path: Path, profile: dict) -> int:
    """Observe a newer atomic profile cursor even in an already-running worker."""
    through = int(profile.get("ack_cursor", 0))
    try:
        current = json.loads(profile_path.read_text())
        if scope(current) != scope(profile):
            raise ClientError("Profile acknowledgement scope changed")
    except FileNotFoundError:
        return through
    except (OSError, ValueError):
        raise ClientError("AgentBus profile acknowledgement is unreadable") from None
    if isinstance(current, dict) and current.get("identity") == profile["identity"]:
        through = max(through, int(current.get("ack_cursor", 0)))
    return through


def _events_after_ack(events: list[dict], through: int) -> list[dict]:
    return [event for event in events if not (
        event.get("kind") == "MESSAGE" and isinstance(event.get("message"), dict)
        and isinstance(event["message"].get("cursor"), int)
        and event["message"]["cursor"] <= through
    )]


def change_spool(profile_path: Path, profile: dict, change: Callable[[dict], T],
                 *, reconcile_ack: bool = True) -> T:
    """Serialize worker and foreground changes to one disposable projection."""
    lock_path = _spool_lock(profile_path)
    if lock_path.is_symlink():
        raise ClientError("Refusing symlinked AgentBus poll lock.")
    with lock_path.open("a") as lock:
        os.chmod(lock_path, 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = spool_path(profile_path)
        if path.is_symlink():
            raise ClientError("Refusing symlinked AgentBus poll state.")
        try:
            state = json.loads(path.read_text())
        except FileNotFoundError:
            state = _default_spool(profile)
        verify_projection(state, profile)
        before = json.dumps(state, sort_keys=True)
        through = _ack_cursor(profile_path, profile) if reconcile_ack else None
        if through is not None:
            state["events"] = _events_after_ack(state["events"], through)
        result = change(state)
        if through is not None:
            state["events"] = _events_after_ack(state["events"], through)
        if json.dumps(state, sort_keys=True) != before:
            atomic_json(path, state)
        return result


def read_spool_events(profile_path: Path, *, profile: dict | None = None) -> list[dict]:
    """Read the atomically replaced queue without creating locks or state."""
    path = spool_path(profile_path)
    if path.is_symlink():
        raise ClientError("Refusing symlinked AgentBus poll state.")
    try:
        state = json.loads(path.read_text())
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        raise ClientError("AgentBus poll state is unreadable") from None
    if not isinstance(state, dict) or not isinstance(state.get("events"), list):
        raise ClientError("AgentBus poll state has an unsupported schema")
    if profile is not None:
        verify_projection(state, profile)
    return (state["events"] if profile is None else
            _events_after_ack(state["events"], _ack_cursor(profile_path, profile)))


def _routine_message(event: dict, identity: str) -> bool:
    if event["kind"] != "MESSAGE":
        return False
    message = event["message"]
    return not (
        message.get("action_reason") == "claimed by this identity" or
        (message.get("audience") in {"direct", "informational"} and
         (message.get("actionable") is True or message.get("recipient") == identity))
    )


def peek_event(profile_path: Path, profile: dict, *, quiet: bool = False, station: bool = False) -> dict | None:
    def priority(event: dict) -> int:
        if event["kind"] == "CONTROL":
            control = event.get('control')
            return -1 if isinstance(control, dict) and control.get('kind') == 'stop_end_turn' else 0
        if event["kind"] == "POLICY_CHANGED":
            return 1
        if event["kind"] == "ATTENTION_REQUIRED":
            return 2
        message = event["message"]
        if (message.get("audience") in {"direct", "informational"} and
                (message.get("actionable") is True or message.get("recipient") == profile["identity"]) and message.get("kind") == "blocker"):
            return 3
        if (message.get("audience") in {"direct", "informational"} and
                (message.get("actionable") is True or message.get("recipient") == profile["identity"])):
            return 4
        if message.get("action_reason") == "claimed by this identity":
            return 5
        if message.get("audience") == "broadcast":
            return 6
        return 7

    def pick(state: dict) -> dict | None:
        if quiet:
            # The service inbox remains authoritative; this is disposable
            # presentation state, not an acknowledgement or deletion.
            state["events"] = [event for event in state["events"]
                               if not _routine_message(event, profile["identity"])]
        events = sorted(state["events"], key=lambda event: (
            priority(event),
            station and event["kind"] == "MESSAGE" and bool(event.get("preview")) == state.get("last_preview", False),
            event["message"]["cursor"] if event["kind"] == "MESSAGE" else event["id"],
        ))
        for event in events:
            if (station and event["kind"] == "ATTENTION_REQUIRED" and event["id"] == "transport"
                    and state.get("transport_shown") == event):
                continue
            return event
        return None

    return change_spool(profile_path, profile, pick)


def reconcile_announcement_snapshot(profile_path: Path, profile: dict, response: dict,
                                    observed_ids: set[str]) -> None:
    """Retire only prior ordinary notices absent from a fresh complete service snapshot.

    This changes presentation only. Server outcomes and semantic ACKs stay intact;
    safety controls and notices appended after the request are never retired here.
    """
    if "pending_announcement_ids" not in response:
        return  # Older servers supply no authoritative reconciliation snapshot.
    pending = response["pending_announcement_ids"]
    if (not isinstance(pending, list) or len(pending) > 131072
            or any(not isinstance(item, str) or not item or len(item) > 80 for item in pending)
            or len(set(pending)) != len(pending)):
        raise ClientError("Invalid announcement snapshot; poll evidence retained")
    pending_ids = set(pending)

    def reconcile(state: dict) -> None:
        state["events"] = [event for event in state["events"] if not (
            event.get("kind") == "CONTROL" and event.get("id") in observed_ids
            and isinstance(event.get("control"), dict)
            and event["control"].get("kind") in {"broadcast", "poll"}
            and event["id"] not in pending_ids
        )]
    change_spool(profile_path, profile, reconcile)


def retire_event(profile_path: Path, profile: dict, kind: str, event_id: str, *, presented_bytes=0) -> None:
    def retire(state: dict) -> None:
        if (kind, event_id) == ("ATTENTION_REQUIRED", "transport"):
            state.pop("transport_shown", None)
        if presented_bytes:
            state["last_preview"] = any(e.get("preview") and e["id"] == event_id for e in state["events"])
            state["message_count"] = min(2**53 - 1, state.get("message_count", 0) + 1)
            state["output_bytes"] = min(2**53 - 1, state.get("output_bytes", 0) + presented_bytes)
        state["events"] = [event for event in state["events"]
                           if (event["kind"], event["id"]) != (kind, event_id)]

    change_spool(profile_path, profile, retire)


def retire_acknowledged_messages(profile_path: Path, profile: dict, through: int) -> int:
    """Remove acknowledged message events from the disposable presentation projection.

    The service inbox and the Codex wake projection remain durable authorities;
    this only bounds the foreground poll spool after the profile cursor has
    advanced.  Returning the count makes the cleanup observable without
    exposing or altering message history.
    """

    if through < 0:
        raise ClientError("Acknowledgement cursor must not be negative")

    def retire(state: dict) -> int:
        before = len(state["events"])
        state["events"] = _events_after_ack(state["events"], through)
        return before - len(state["events"])

    return change_spool(profile_path, profile, retire, reconcile_ack=False)


def policy_values_for_revision(profile_path: Path, profile: dict, revision: str) -> dict | None:
    def find(state: dict) -> dict | None:
        return next((event["values"] for event in state["events"]
                     if event["kind"] == "POLICY_CHANGED" and event["revision"] == revision), None)

    return change_spool(profile_path, profile, find)


def _append(state: dict, event: dict) -> None:
    if not any((item["kind"], item["id"]) == (event["kind"], event["id"])
               for item in state["events"]):
        state["events"].append(event)


class ProjectionWait:
    """Watch atomic profile/spool replacements. Always rescan within five seconds."""

    def __init__(self, path):
        self.path = path
        self.fd = -1

    def __enter__(self):
        if sys.platform == "linux":
            try:
                import ctypes
                libc = ctypes.CDLL(None)
                self.fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
                if self.fd >= 0:
                    # MOVED_TO, DELETE, CLOSE_WRITE. Watch the directory since atomic_json replaces inodes.
                    if libc.inotify_add_watch(self.fd, os.fsencode(self.path.parent), 0x288) < 0:
                        self.close()
            except (ImportError, AttributeError, OSError):
                self.close()
        return self

    def current_profile(self, previous):
        from src.agentbus_transport_client import profile_session_token
        if self.path.is_symlink():
            raise ClientError("Refusing symlinked polling profile.")
        try:
            current = json.loads(self.path.read_text())
        except (OSError, ValueError):
            raise ClientError("Polling profile unavailable; reload the joined identity.") from None
        if (scope(current) != scope(previous) or current["identity"] != previous["identity"]
                or profile_session_token(current) != profile_session_token(previous)
                or current["participation"].get("stopped")):
            raise ClientError("Polling session changed or stopped; check participation before continuing.")
        return current

    def close(self):
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1

    def __exit__(self, *_):
        self.close()

    def wait(self, seconds=5.0):
        import select
        import struct
        end = time.monotonic() + seconds
        names = {os.fsencode(self.path.name), os.fsencode(spool_path(self.path).name)}
        while self.fd >= 0 and time.monotonic() < end:
            try:
                poller = select.poll()
                poller.register(self.fd, select.POLLIN)
                if not poller.poll(math.ceil(max(0, end - time.monotonic()) * 1000)):
                    return
                data = os.read(self.fd, 65536)
                if not data:
                    self.close()
                    break
                offset = 0
                while offset < len(data):
                    _, mask, _, length = struct.unpack_from("iIII", data, offset)
                    offset += 16
                    name = data[offset:offset + length].rstrip(b"\0")
                    offset += length
                    if mask & 0xC000:  # queue overflow or invalidated watch
                        self.close()
                        return
                    if name in names:
                        return
            except OSError:
                self.close()
        time.sleep(max(0, end - time.monotonic()))


def _previewed(state, message):
    start, through = state.get("preview_range", (0, 0))
    return start < message["cursor"] <= through


def _recent_page(values, path, profile, high, api_call):
    """One scoped page ahead of a lagging scan. Never advance its cursor."""
    def request(state):
        cursor = max(state["cursor"], profile["ack_cursor"])
        if any(e["kind"] != "MESSAGE" for e in state["events"]):
            return None
        if "preview_range" in state:
            after = max(cursor, state["preview_range"][1])
        elif high - cursor > 100 or (high > cursor and len(state["events"]) >= 100):
            after = max(cursor, high - 100)
        else:
            return None
        room = 16 - sum(bool(e.get("preview")) for e in state["events"])
        return (after, room) if room > 0 and high > after else None

    plan = change_spool(path, profile, request)
    if not plan:
        return
    after, room = plan
    page = scoped_api(values, "/v1/inbox?" + urlencode({
        "identity": profile["identity"], "after": after, "limit": room,
    }), profile, api_call=api_call, timeout_seconds=3)
    messages, through = page["messages"], page["next_cursor"]
    previous = after
    for message in messages:
        if type(message.get("cursor")) is not int or message["cursor"] <= previous:
            raise ClientError("Invalid recent inbox order; presentation state retained")
        previous = message["cursor"]
    if len(messages) > room or type(through) is not int or through < previous:
        raise ClientError("Invalid recent inbox page; presentation state retained")

    def project(state):
        # A worker may have committed an overlapping page during the request.
        if state["cursor"] >= through:
            return
        start = state.get("preview_range", (after,))[0]
        for message in messages:
            if message["cursor"] <= state["cursor"]:
                continue
            lifecycle = message.get("lifecycle")
            if (profile.get("message_lifecycle_version") == 1 and isinstance(lifecycle, dict)
                    and lifecycle.get("state") in {"handled", "expired_unclaimed"}):
                continue
            event = dict(kind="MESSAGE", id=str(message["cursor"]), message=message, preview=True)
            if not profile.get("quiet_mode") or not _routine_message(event, profile["identity"]):
                _append(state, event)
        state["preview_range"] = [start, through]
    change_spool(path, profile, project)


def present_events(ns, values, profile, path, *, api_call, high_water=None):
    from src.agentbus_client import record_observed_cursor
    from src.agentbus_presentation_client import render_event, station_text

    lock_path = path.with_name(path.name + ".consumer.lock")
    if lock_path.is_symlink():
        raise ClientError("Refusing symlinked presentation lock.")
    with lock_path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ClientError("A poll consumer is already waiting for this profile. Reuse that consumer.") from None
        station = ns.command == "station"
        count = 0
        size = 0
        foreground_check_in(values, path, profile, api_call=api_call)
        if station and type(high_water) is int:
            _recent_page(values, path, profile, high_water, api_call)
        last_ensure = None
        waited = False
        with ProjectionWait(path) as watcher:
            while True:
                if last_ensure is None or time.monotonic() - last_ensure >= 5:
                    ensure_worker(path, values)
                    last_ensure = time.monotonic()
                event = peek_event(path, profile, quiet=bool(profile.get("quiet_mode", False)), station=station)
                if event is None:
                    if count or ns.check:
                        return 0
                    watcher.wait()
                    waited = True
                    profile = watcher.current_profile(profile)
                    continue
                if waited and event["kind"] == "MESSAGE":
                    foreground_check_in(values, path, profile, api_call=api_call)
                    waited = False
                    continue
                profile = watcher.current_profile(profile)
                if reconcile_message_event(values, path, profile, event, api_call=api_call):
                    continue
                budget = profile["participation"]["policy_values"].get("presentation_budget_bytes")
                if station:
                    rendered, complete = station_text(event, budget)
                else:
                    rendered = render_event(event, json_mode=ns.json, budget_bytes=budget)
                    complete = ns.json or budget is None or rendered == render_event(
                        event, json_mode=False, budget_bytes=None)
                length = len(rendered.encode()) + 1
                if count and event["kind"] == "MESSAGE" and size + length > 4096:
                    return 0
                print(rendered, flush=True)
                if event["kind"] != "MESSAGE":
                    if station and event["kind"] == "ATTENTION_REQUIRED" and event["id"] == "transport":
                        def remember(state):
                            if event in state["events"]:
                                state["transport_shown"] = event
                        change_spool(path, profile, remember)
                    return 0
                if complete:
                    profile = record_observed_cursor(values, profile, event["message"]["cursor"])
                retire_event(path, profile, "MESSAGE", event["id"], presented_bytes=length)
                count += 1
                size += length
                if not station or count >= ns.limit or size >= 4096:
                    return 0


def _worker_lock(profile_path: Path) -> Path:
    return profile_path.with_name(profile_path.name + ".worker.lock")


def worker_running(profile_path: Path) -> bool:
    """Observe the worker's lifetime lock without starting a process."""
    path = _worker_lock(profile_path)
    if path.is_symlink():
        raise ClientError("Refusing symlinked AgentBus worker lock.")
    try:
        with path.open("rb") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            fcntl.flock(lock, fcntl.LOCK_UN)
            return False
    except FileNotFoundError:
        return False


def ensure_worker(profile_path: Path, values: dict[str, str]) -> None:
    """Start one worker if none holds the per-profile lifetime lock."""
    lock_path = _worker_lock(profile_path)
    if lock_path.is_symlink():
        raise ClientError("Refusing symlinked AgentBus worker lock.")
    with lock_path.open("a") as lock:
        os.chmod(lock_path, 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        # The child acquires this same lock. Concurrent starters may launch a
        # second child, but only one can enter the polling loop.
        fcntl.flock(lock, fcntl.LOCK_UN)
    log_path = profile_path.with_name(profile_path.name + ".worker.log")
    if log_path.is_symlink():
        raise ClientError("Refusing symlinked AgentBus worker log.")
    with log_path.open("ab") as log:
        os.chmod(log_path, 0o600)
        subprocess.Popen(
            [sys.executable, "-m", "src.agentbus_poll_client", str(profile_path)],
            cwd=Path(__file__).resolve().parents[1], env=values,
            stdin=subprocess.DEVNULL, stdout=log, stderr=log,
            start_new_session=True, close_fds=True,
        )


def _worker(profile_path: Path, values: dict[str, str]) -> None:
    interval: float | None = None
    policy: dict = {}
    next_control = 0.0
    next_inbox = 0.0
    failures = 0
    checks = empty = suppressed = duplicates = 0
    while True:
        profile = json.loads(profile_path.read_text())
        session = profile.get("participation")
        if not session or session.get("stopped"):
            return
        if not policy:
            policy = session.get("policy_values") or {}
        control_max = float(policy.get("control_check_max_seconds", 30))
        request_timeout = min(5.0, control_max / 3)
        instant = time.monotonic()
        if instant < min(next_control, next_inbox):
            time.sleep(min(1.0, next_control - instant, next_inbox - instant))
            continue
        try:
            service_healthy = False
            if instant >= next_control:
                reported_backoff = min(float(policy["max_interval_seconds"]),
                                       max(float(policy["initial_interval_seconds"]),
                                           interval or float(policy["initial_interval_seconds"])))
                observed_controls = {event["id"] for event in read_spool_events(profile_path, profile=profile)
                                     if event.get("kind") == "CONTROL"}
                presented, output = change_spool(profile_path, profile, lambda state: (
                    state.get("message_count", 0), state.get("output_bytes", 0)))
                counters = (checks, empty, suppressed, duplicates, presented, output)
                response = scoped_api(values, f"/v1/sessions/{session['session_id']}/check-in", profile,
                               {"current_backoff_seconds": reported_backoff},
                               timeout_seconds=request_timeout, api_call=api, poll_counts=counters)
                service_healthy = True
                project_check_in(profile_path, profile, response, observed_controls)
                if "controls" not in response:
                    changed_policy = response["values"] != policy
                    policy = response["values"]
                    control_max = float(policy["control_check_max_seconds"])
                    if changed_policy:
                        interval = min(float(policy["max_interval_seconds"]),
                                       max(float(policy["initial_interval_seconds"]),
                                           interval or float(policy["initial_interval_seconds"])))
                        next_inbox = min(next_inbox, time.monotonic() + interval)
                next_control = instant + control_max
            # Policy transitions must be acknowledged before new ordinary work.
            pending_policy = peek_event(profile_path, profile)
            if pending_policy and pending_policy["kind"] in {"CONTROL", "POLICY_CHANGED"}:
                next_inbox = max(next_inbox, time.monotonic() + control_max)
            elif time.monotonic() >= next_inbox:
                queued = change_spool(profile_path, profile, lambda state: sum(
                    event["kind"] == "MESSAGE" and not event.get("preview") for event in state["events"]
                ))
                if queued >= 100:
                    next_inbox = time.monotonic() + float(policy["initial_interval_seconds"])
                else:
                    def cursor_of(state: dict) -> int:
                        return max(int(state["cursor"]), _ack_cursor(profile_path, profile))
                    cursor = change_spool(profile_path, profile, cursor_of)
                    page = scoped_api(values, "/v1/inbox?" + urlencode({
                        "identity": profile["identity"], "after": cursor, "limit": 100 - queued,
                    }), profile, timeout_seconds=request_timeout, api_call=api)
                    service_healthy = True
                    def record_messages(state: dict) -> int:
                        nonlocal suppressed, duplicates
                        relevant = 0
                        ack_floor = _ack_cursor(profile_path, profile)
                        for message in page["messages"]:
                            if message["cursor"] <= ack_floor or _previewed(state, message):
                                continue
                            lifecycle = message.get('lifecycle')
                            if (profile.get('message_lifecycle_version') == 1 and isinstance(lifecycle, dict)
                                    and lifecycle.get('state') in {'handled', 'expired_unclaimed'}):
                                continue  # Private scan advances; semantic ACK does not.
                            event = {"kind": "MESSAGE", "id": str(message["cursor"]),
                                     "message": message}
                            if not profile.get("quiet_mode", False) or not _routine_message(event, profile["identity"]):
                                before = len(state["events"])
                                _append(state, event)
                                if len(state["events"]) == before:
                                    duplicates += 1
                                else:
                                    relevant += 1
                            else:
                                suppressed += 1
                        state["cursor"] = max(int(state["cursor"]), int(page["next_cursor"]))
                        if "preview_range" in state and state["cursor"] >= state["preview_range"][1]:
                            state.pop("preview_range")
                        return relevant
                    relevant = change_spool(profile_path, profile, record_messages)
                    checks += 1
                    empty += int(not page["messages"])
                    if relevant:
                        interval = float(policy["initial_interval_seconds"])
                    else:
                        interval = next_inbox_interval_values(
                            policy, interval, semantic_delta=False,
                        )
                    next_inbox = time.monotonic() if page["has_more"] else time.monotonic() + interval
            # A durable alarm outlives process-local failures. Only authenticated
            # service success can retire it, including when presentation is full.
            if service_healthy:
                retire_event(profile_path, profile, "ATTENTION_REQUIRED", "transport")
                failures = 0
        except (ClientError, KeyError, ValueError, OSError) as exc:
            failures += 1
            if failures == 3:
                reason = str(exc)
                change_spool(profile_path, profile, lambda state: _append(state, {
                    "kind": "ATTENTION_REQUIRED", "id": "transport", "reason": reason,
                }))
            retry = min(control_max, 2 ** min(failures, 5))
            next_control = time.monotonic() + retry
            next_inbox = time.monotonic() + retry


def main() -> int:
    profile_path = Path(sys.argv[1])
    lock_path = _worker_lock(profile_path)
    if lock_path.is_symlink():
        raise ClientError("Refusing symlinked AgentBus worker lock.")
    with lock_path.open("a") as lock:
        os.chmod(lock_path, 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        _, values = configuration()
        try:
            _worker(profile_path, values)
        except Exception:
            profile = json.loads(profile_path.read_text())
            change_spool(profile_path, profile, lambda state: _append(state, {
                "kind": "ATTENTION_REQUIRED", "id": "worker-failed",
                "reason": "poll worker failed; inspect its private log",
            }))
            raise
    return 0


def project_check_in(profile_path: Path, profile: dict, response: dict, observed_ids: set[str]) -> None:
    """Project fresh exact-session controls without manufacturing read receipts."""
    events = []
    if 'controls' in response:
        controls = response['controls']
        if (not isinstance(controls, list) or len(controls) > 131072
                or any(not isinstance(c, dict) or not isinstance(c.get('control_id'), str)
                       or not 1 <= len(c['control_id']) <= 80 or not isinstance(c.get('kind'), str)
                       for c in controls)):
            raise ClientError('Invalid control projection; evidence retained')
        events = [{'kind': 'CONTROL', 'id': c['control_id'], 'control': c} for c in controls]
    elif response.get('ack_required') is True:
        if (not isinstance(response.get('revision'), str) or not response['revision']
                or not isinstance(response.get('values'), dict) or not isinstance(response.get('sources'), dict)):
            raise ClientError('Invalid policy projection; evidence retained')
        events = [{'kind': 'POLICY_CHANGED', 'id': response['revision'], 'revision': response['revision'],
                   'values': response['values'], 'sources': response['sources']}]
    reconcile_announcement_snapshot(profile_path, profile, response, observed_ids)
    if events:
        def record(state):
            for event in events:
                _append(state, event)
        change_spool(profile_path, profile, record)


def foreground_check_in(values: dict, profile_path: Path, profile: dict, *, api_call=api) -> dict:
    """Fetch exact-session controls before selecting a cached foreground event."""
    observed = {event['id'] for event in read_spool_events(profile_path, profile=profile)
                if event.get('kind') == 'CONTROL'}
    session = profile['participation']
    result = scoped_api(values, f"/v1/sessions/{session['session_id']}/check-in", profile,
                        {}, api_call=api_call, timeout_seconds=3)
    if (not isinstance(result, dict) or
            ('controls' not in result and type(result.get('ack_required')) is not bool)):
        raise ClientError('Invalid check-in snapshot; cached evidence retained')
    project_check_in(profile_path, profile, result, observed)
    return result


def reconcile_message_event(values: dict, profile_path: Path, profile: dict, event: dict, *, api_call=api) -> bool:
    """Retire a cached target only on fresh authenticated terminal recipient truth."""
    if profile.get('message_lifecycle_version') != 1 or event.get('kind') != 'MESSAGE':
        return False
    message = event.get('message') or {}
    lifecycle = message.get('lifecycle')
    if not isinstance(lifecycle, dict) or lifecycle.get('state') not in {
            'unclaimed', 'picked_up', 'handled', 'expired_unclaimed', 'recovery_required'}:
        return False
    cursor = message.get('cursor')
    if type(cursor) is not int or cursor < 1 or event.get('id') != str(cursor):
        raise ClientError('Cached message reference is invalid; evidence retained')
    result = scoped_api(values, f'/v1/messages/{cursor}/outcome', profile, api_call=api_call, timeout_seconds=3)
    if result.get('cursor') == cursor and result.get('scope') == 'sender':
        own = result.get('recipient_outcome')
        if (isinstance(own, dict) and own.get('scope') == 'recipient'
                and own.get('chat_id') == profile['chat_id']
                and own.get('session_id') == profile['participation']['session_id']):
            result = {**own, 'cursor': cursor}
    if result.get('cursor') != cursor or result.get('scope') != 'recipient':
        raise ClientError('Cached message outcome scope differs; evidence retained')
    if result.get('state') in {'handled', 'expired_unclaimed'}:
        retire_event(profile_path, profile, 'MESSAGE', str(cursor))
        return True
    if result.get('state') in {'unclaimed', 'picked_up', 'recovery_required'}:
        snapshot = {key: result[key] for key in
                    ('state', 'deadline', 'deadline_elapsed', 'lease_elapsed', 'owned_by_this_session')
                    if key in result}

        def refresh(state):
            for item in state['events']:
                if (item.get('kind') == 'MESSAGE' and item.get('id') == str(cursor)
                        and item.get('message', {}).get('cursor') == cursor):
                    item['message']['lifecycle'] = {**item['message'].get('lifecycle', {}), **snapshot}

        change_spool(profile_path, profile, refresh)
        message['lifecycle'] = {**lifecycle, **snapshot}
    return False


if __name__ == "__main__":
    raise SystemExit(main())
