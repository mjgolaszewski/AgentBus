"""Minimal host-owned Codex app-server protocol for the optional wake adapter."""

from __future__ import annotations

import hashlib
import json
import os
import select
import subprocess
import threading
import time
from typing import Any, Callable


class CodexHostError(Exception):
    """The Codex host rejected or could not complete a read/resume operation."""


class TurnStartUncertain(CodexHostError):
    """A turn-start request was sent, but its acceptance is not known."""


class TurnCompletionUncertain(CodexHostError):
    """An accepted turn has no trustworthy terminal host observation."""


class CodexHostRejected(CodexHostError):
    """The host explicitly rejected a request."""


class _Execution:
    """One opaque local reservation per dedicated stdio transport, never a host lease."""

    def __init__(self, thread: str):
        self.worker = threading.current_thread()
        self.thread = thread
        self.turn: str | None = None
        self.started = False
        self.closed = False


class CodexAppServer:
    """Launch one dedicated standalone stdio child. Never attach to an editor writer."""

    def __init__(self, command: tuple[str, ...] = ("codex", "app-server", "--listen", "stdio://"),
                 timeout: float = 10.0):
        self._execution: _Execution | None = None
        self._reservation = threading.Lock()
        self.command = command
        self.timeout = timeout
        self.proc: subprocess.Popen[bytes] | None = None
        self.buffer = bytearray()
        self.next_id = 1
        self.terminal_turns: dict[tuple[str, str], str] = {}
        self.rejected_turn_requests: set[tuple[str, str]] = set()
        self.interrupt_requested: set[tuple[str, str]] = set()
        self.last_turn_status = "unknown"
        self.turn_observer: Callable[[str, str, str], None] | None = None

    def _reserve(self, thread_id: str) -> _Execution:
        if not self._reservation.acquire(blocking=False):
            raise CodexHostError("Codex execution reservation busy")
        try:
            if self._execution is not None:
                raise CodexHostError("Use a fresh transport for a new execution")
            self._execution = _Execution(thread_id)
            self.terminal_turns.clear()
            self.rejected_turn_requests.clear()
            self.interrupt_requested.clear()
            return self._execution
        finally:
            self._reservation.release()

    def _check(self, execution: _Execution | None) -> None:
        if (execution is not self._execution or (execution is not None and
                (execution.closed or execution.worker is not threading.current_thread()))):
            raise TurnCompletionUncertain("Stale Codex execution; retain unread input and reconcile")

    def set_turn_observer(self, observer: Callable[[str, str, str], None]) -> None:
        self.turn_observer = observer

    def __enter__(self) -> CodexAppServer:
        if self.proc is not None or self._execution is not None:
            raise CodexHostError("Use a fresh standalone transport")
        try:
            self.proc = subprocess.Popen(
                self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, close_fds=True,
            )
            self.request("initialize", {"clientInfo": {
                "name": "agentbus_codex_wake", "title": "AgentBus Codex Wake Adapter",
                "version": "0.1.0",
            }})
            self._send({"method": "initialized", "params": {}})
        except (OSError, CodexHostError):
            self.__exit__(None, None, None)
            raise CodexHostError("Codex app-server proxy is unavailable or refused initialization") from None
        return self

    def __exit__(self, *_args: object) -> None:
        if self._execution is not None:
            self._execution.closed = True
        self.turn_observer = None
        if self.proc is None:
            return
        try:
            if self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise TurnCompletionUncertain("Standalone child drain unconfirmed. Inspect process before retry.") from exc
        finally:
            for pipe in (self.proc.stdin, self.proc.stdout):
                if pipe is not None:
                    pipe.close()
        self.proc = None

    def _send(self, message: dict[str, Any], *, deadline: float | None = None) -> None:
        if self.proc is None or self.proc.stdin is None:
            raise CodexHostError("Codex host connection is closed")
        deadline = deadline if deadline is not None else time.monotonic() + self.timeout
        payload = memoryview(json.dumps(message, separators=(",", ":")).encode() + b"\n")
        try:
            descriptor = self.proc.stdin.fileno()
            os.set_blocking(descriptor, False)
            while payload:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not select.select([], [descriptor], [], remaining)[1]:
                    raise CodexHostError("Codex host request timed out during send")
                try:
                    payload = payload[os.write(descriptor, payload):]
                except BlockingIOError:
                    continue
        except (OSError, BrokenPipeError):
            raise CodexHostError("Codex host connection closed during request") from None

    def _receive(self, deadline: float) -> dict[str, Any]:
        execution = self._execution
        self._check(execution)
        if self.proc is None or self.proc.stdout is None:
            raise CodexHostError("Codex host connection is closed")
        while True:
            if time.monotonic() >= deadline:
                raise CodexHostError("Codex host request timed out")
            self._check(execution)
            if b"\n" in self.buffer:
                line, _, remainder = self.buffer.partition(b"\n")
                self.buffer = bytearray(remainder)
                try:
                    value = json.loads(line)
                except ValueError:
                    raise CodexHostError("Codex host returned invalid JSON") from None
                if not isinstance(value, dict):
                    raise CodexHostError("Codex host returned an invalid frame")
                return value
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise CodexHostError("Codex host request timed out")
            readable, _, _ = select.select([self.proc.stdout], [], [], remaining)
            if not readable:
                raise CodexHostError("Codex host request timed out")
            chunk = os.read(self.proc.stdout.fileno(), 65536)
            if not chunk:
                raise CodexHostError("Codex host connection closed")
            self.buffer.extend(chunk)
            if len(self.buffer) > 2_000_000:
                raise CodexHostError("Codex host frame exceeded size limit")

    def request(self, method: str, params: dict[str, Any], *, deadline: float | None = None) -> dict[str, Any]:
        execution = self._execution
        self._check(execution)
        deadline = min(deadline, time.monotonic() + self.timeout) if deadline is not None else time.monotonic() + self.timeout
        if time.monotonic() >= deadline:
            raise CodexHostError("Codex host recovery deadline exhausted")
        request_id = self.next_id
        self.next_id += 1
        self._send({"method": method, "id": request_id, "params": params}, deadline=deadline)
        while True:
            self._check(execution)
            frame = self._receive(deadline)
            self._check(execution)
            if frame.get("id") == request_id and "method" not in frame:
                if "error" in frame:
                    error = frame["error"]
                    detail = error.get("message", "unknown error") if isinstance(error, dict) else "unknown error"
                    if method == "turn/start" and (not isinstance(error, dict) or
                            error.get("code") not in (-32601, -32602, 400, 401, 403, 409)):
                        raise TurnStartUncertain("Host write may have committed; reconcile original attempt")
                    raise CodexHostRejected(f"Codex host rejected {method}: {detail}")
                result = frame.get("result")
                if not isinstance(result, dict):
                    raise CodexHostError(f"Codex host returned no result for {method}")
                return result
            if "method" in frame and "id" in frame:
                self._reject_server_request(frame, deadline=deadline)
                continue
            self._observe_terminal(frame, execution)

    def _reject_server_request(self, frame: dict[str, Any], *, deadline: float | None = None) -> None:
        params = frame.get("params")
        if isinstance(params, dict):
            thread_id, turn_id = params.get("threadId"), params.get("turnId")
            if isinstance(thread_id, str) and isinstance(turn_id, str):
                self.rejected_turn_requests.add((thread_id, turn_id))
        self._send({"id": frame["id"], "error": {"code": -32601,
                                                 "message": "AgentBus wake adapter cannot approve host requests"}}, deadline=deadline)

    def _request_interrupt(self, thread_id: str, turn_id: str, execution: _Execution | None) -> None:
        self._check(execution)
        if execution is None or (execution.thread, execution.turn) != (thread_id, turn_id):
            raise TurnCompletionUncertain("No matching local execution for interrupt")
        key = (thread_id, turn_id)
        if key in self.interrupt_requested or key in self.terminal_turns:
            return
        self.interrupt_requested.add(key)
        try:
            self.request("turn/interrupt", {"threadId": thread_id, "turnId": turn_id})
        except CodexHostError:
            # A terminal notification may race an already-terminal rejection.
            # The caller still waits for the exact terminal fact or times out.
            pass

    def _observe_terminal(self, frame: dict[str, Any], execution: _Execution | None = None) -> None:
        self._check(execution)
        if frame.get("method") not in {"turn/started", "turn/completed"}:
            return
        params = frame.get("params")
        turn = params.get("turn") if isinstance(params, dict) else None
        if execution is not None:
            if (not isinstance(params, dict) or params.get("threadId") != execution.thread
                    or not isinstance(turn, dict) or not isinstance(turn.get("id"), str) or not turn["id"]
                    or (execution.turn is not None and turn["id"] != execution.turn)):
                return
            if frame["method"] == "turn/started":
                if execution.started or (execution.thread, turn["id"]) in self.terminal_turns:
                    execution.closed = True
                    raise TurnCompletionUncertain("Repeated start; execution identity uncertain")
                execution.started = True
        if (self.turn_observer is not None and isinstance(params, dict)
                and isinstance(params.get("threadId"), str) and isinstance(turn, dict)
                and isinstance(turn.get("id"), str) and isinstance(turn.get("status"), str)):
            self.turn_observer(params["threadId"], turn["id"], turn["status"])
            self._check(execution)
        if frame.get("method") != "turn/completed":
            return
        if (isinstance(params, dict) and isinstance(params.get("threadId"), str)
                and params["threadId"] and isinstance(turn, dict)
                and isinstance(turn.get("id"), str) and turn["id"]
                and turn.get("status") in {"completed", "interrupted", "failed"}):
            self.terminal_turns[(params["threadId"], turn["id"])] = turn["status"]

    def _terminal_until(self, thread_id: str, turn_id: str, deadline: float,
                        execution: _Execution | None = None) -> str:
        self._check(execution)
        if execution and (execution.thread, execution.turn) != (thread_id, turn_id):
            raise TurnCompletionUncertain("Cannot consume another execution's terminal")
        key = (thread_id, turn_id)
        if key in self.rejected_turn_requests and key not in self.terminal_turns:
            self._request_interrupt(thread_id, turn_id, execution)
        while key not in self.terminal_turns:
            self._check(execution)
            frame = self._receive(deadline)
            self._check(execution)
            if "method" in frame and "id" in frame:
                self._reject_server_request(frame, deadline=deadline)
                if (thread_id, turn_id) in self.rejected_turn_requests:
                    self._request_interrupt(thread_id, turn_id, execution)
                continue
            self._observe_terminal(frame, execution)
        self._check(execution)
        self.rejected_turn_requests.discard((thread_id, turn_id))
        self.interrupt_requested.discard((thread_id, turn_id))
        if execution is not None:
            execution.closed = True
        return self.terminal_turns.pop(key)

    def await_turn_terminal(self, thread_id: str, turn_id: str, *, max_seconds: float = 3600) -> str:
        """Keep the owning stdio transport open through exact terminal status."""
        execution = self._execution
        self._check(execution)
        if execution is None or (execution.thread, execution.turn) != (thread_id, turn_id):
            raise TurnCompletionUncertain("No matching execution for terminal wait")
        try:
            return self._terminal_until(thread_id, turn_id, time.monotonic() + max_seconds, execution)
        except CodexHostError:
            # A malformed frame can be recoverable while the accepted turn is
            # still running. Give every first wait error the same exact-turn
            # interrupt and terminal grace as a timeout.
            pass
        self._request_interrupt(thread_id, turn_id, execution)
        try:
            return self._terminal_until(thread_id, turn_id, time.monotonic() + self.timeout, execution)
        except CodexHostError:
            raise TurnCompletionUncertain("Codex turn did not reach a terminal host state") from None

    def read_thread(self, thread_id: str) -> dict[str, Any]:
        thread = self.request("thread/read", {"threadId": thread_id,
                                               "includeTurns": False}).get("thread")
        if not isinstance(thread, dict) or thread.get("id") != thread_id:
            raise CodexHostError("Codex host did not return the exact bound thread")
        return thread

    def resume(self, thread_id: str) -> dict[str, Any]:
        # Resume responses otherwise hydrate the entire conversation. Large
        # saved threads can exceed our bounded host frame before turn/start.
        thread = self.request("thread/resume", {"threadId": thread_id,
                                                 "excludeTurns": True}).get("thread")
        if not isinstance(thread, dict) or thread.get("id") != thread_id:
            raise CodexHostError("Codex host resumed a different thread")
        return thread

    def start_turn(self, thread_id: str, prompt: str) -> str:
        execution = self._reserve(thread_id)
        try:
            turn_id = self._submit(thread_id, prompt)
            self._check(execution)
            execution.turn = turn_id
            return turn_id
        finally:
            if execution.turn is None:
                execution.closed = True

    def _submit(self, thread_id: str, prompt: str) -> str:
        try:
            result = self.request("turn/start", {"threadId": thread_id,
                                                  "input": [{"type": "text", "text": prompt}]})
        except CodexHostRejected:
            raise
        except CodexHostError:
            # The request might have crossed the transport before any error or
            # timeout. Only a later host-history reconciliation can prove truth.
            raise TurnStartUncertain("Codex turn-start outcome is uncertain; reconcile before retry") from None
        turn = result.get("turn")
        if (not isinstance(turn, dict) or not isinstance(turn.get("id"), str)
                or not turn["id"].strip()):
            raise TurnStartUncertain("Codex turn-start response omitted a turn ID")
        self.last_turn_status = str(turn.get("status", "unknown"))
        return turn["id"]

    def find_attempt(self, thread_id: str, attempt_id: str, *,
                     digest: str | None = None) -> tuple[str, str] | None:
        # A saved rollout may be hundreds of megabytes. Inspect only recent
        # turn summaries and their first bounded item pages; never hydrate the
        # full thread to reconcile an uncertain, just-started attempt.
        marker = f"AGENTBUS_WAKE_ATTEMPT={attempt_id}"
        deadline = time.monotonic() + self.timeout
        matches: list[tuple[str, str]] = []
        seen_turns: set[str] = set()
        seen_items: set[str] = set()
        turn_cursor: str | None = None
        for _ in range(3):
            params: dict[str, Any] = {"threadId": thread_id, "limit": 8,
                                      "sortDirection": "desc", "itemsView": "notLoaded"}
            if turn_cursor is not None:
                params["cursor"] = turn_cursor
            page = self.request("thread/turns/list", params, deadline=deadline)
            turns = page.get("data")
            if not isinstance(turns, list) or len(turns) > 8:
                raise CodexHostError("Codex host returned invalid turn pagination")
            for turn in turns:
                if (not isinstance(turn, dict) or not isinstance(turn.get("id"), str)
                        or not turn["id"].strip()):
                    raise CodexHostError("Codex host returned an invalid turn summary")
                if turn["id"] in seen_turns:
                    raise CodexHostError("Repeated turn projection. Preserve custody.")
                seen_turns.add(turn["id"])
                item_cursor: str | None = None
                for _ in range(2):
                    item_params: dict[str, Any] = {"threadId": thread_id,
                                                   "turnId": turn["id"], "limit": 8,
                                                   "sortDirection": "asc"}
                    if item_cursor is not None:
                        item_params["cursor"] = item_cursor
                    item_page = self.request("thread/items/list", item_params, deadline=deadline)
                    entries = item_page.get("data")
                    if not isinstance(entries, list) or len(entries) > 8:
                        raise CodexHostError("Codex host returned invalid item pagination")
                    for entry in entries:
                        if not isinstance(entry, dict) or entry.get("turnId") != turn["id"]:
                            raise CodexHostError("Codex host returned an uncorrelated history item")
                        item = entry.get("item")
                        content = item.get("content") if isinstance(item, dict) else None
                        if (not isinstance(item, dict) or not isinstance(item.get("type"), str)
                                or (item["type"] == "userMessage" and (not isinstance(content, list)
                                    or any(not isinstance(part, dict) or (part.get("type") == "text"
                                           and not isinstance(part.get("text"), str)) for part in content)))):
                            raise CodexHostError("Codex host returned malformed original history")
                        item_id = item.get("id")
                        if "id" in item:
                            if not isinstance(item_id, str) or not item_id.strip() or item_id in seen_items:
                                raise CodexHostError("Ambiguous projected item identity")
                            seen_items.add(item_id)
                        if item["type"] != "userMessage" or not isinstance(content, list):
                            continue
                        for part in content:
                            if part.get("type") != "text" or marker not in part["text"].splitlines():
                                continue
                            if len(content) != 1 or part["text"].splitlines().count(marker) != 1:
                                raise CodexHostError("Ambiguous attempt input")
                            if digest is not None and hashlib.sha256(part["text"].encode()).hexdigest() != digest:
                                raise CodexHostError("Attempt input differs from retained submission")
                            matches.append((turn["id"], str(turn.get("status", "unknown"))))
                            if len(matches) > 1:
                                raise CodexHostError("Codex host recovery has contradictory attempt matches")
                    next_item = item_page.get("nextCursor")
                    if next_item is None:
                        break
                    if not isinstance(next_item, str) or next_item == item_cursor:
                        raise CodexHostError("Codex host returned an invalid item cursor")
                    item_cursor = next_item
                else:
                    raise CodexHostError("Codex host item recovery budget exhausted")
            next_turn = page.get("nextCursor")
            if next_turn is None:
                break
            if not isinstance(next_turn, str) or next_turn == turn_cursor:
                raise CodexHostError("Codex host returned an invalid turn cursor")
            turn_cursor = next_turn
        else:
            raise CodexHostError("Codex host turn recovery budget exhausted")
        return next(iter(matches)) if matches else None
