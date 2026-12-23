"""Exercise the real JSON-line host protocol against a local inert fake."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

from src.agentbus_codex_rpc_client import CodexAppServer, CodexHostError, CodexHostRejected, TurnStartUncertain

FAKE_HOST = '''
import json, pathlib, sys, time
mode = sys.argv[1]
calls = pathlib.Path(sys.argv[2])
approval_rejected = False
for line in sys.stdin:
    item = json.loads(line)
    method = item.get("method")
    if mode in {"approval", "approval-early", "approval-other", "approval-grace"} and item.get("id") == 99 and method is None:
        approval_rejected = isinstance(item.get("error"), dict)
        with calls.open("a") as stream:
            stream.write(json.dumps({"method": "approval-response", "error": item.get("error")}) + "\\n")
        continue
    if method == "initialized":
        continue
    with calls.open("a") as stream:
        stream.write(json.dumps({"method": method, "params": item.get("params")}) + "\\n")
    if method == "turn/start" and mode == "drop":
        sys.exit(0)
    if method == "turn/start" and mode == "reject":
        result = {"error": {"code": 409, "message": "thread is active"}}
    elif method == "thread/read":
        if item["params"].get("includeTurns") is True:
            result = {"error": {"code": 413, "message": "full thread exceeds frame limit"}}
        else:
            result = {"result": {"thread": {"id": item["params"]["threadId"],
                "status": {"type": "idle"}, "turns": []}}}
    elif method == "thread/turns/list":
        params = item["params"]
        if (params.get("sortDirection") != "desc" or params.get("itemsView") != "notLoaded"
                or not isinstance(params.get("limit"), int) or params["limit"] > 100):
            result = {"error": {"code": 413, "message": "turn page must be bounded metadata"}}
        else:
            result = {"result": {"data": [
                {"id": "turn-new", "status": "completed", "itemsView": "notLoaded", "items": []},
                {"id": "turn-old", "status": "completed", "itemsView": "notLoaded", "items": []}],
                "nextCursor": None, "backwardsCursor": "older"}}
    elif method == "thread/items/list":
        params = item["params"]
        if (params.get("sortDirection") != "asc" or not params.get("turnId")
                or not isinstance(params.get("limit"), int) or params["limit"] > 100):
            result = {"error": {"code": 413, "message": "item page must be bounded by turn"}}
        else:
            marker = "AGENTBUS_WAKE_ATTEMPT=other"
            if params["turnId"] == "turn-old" and mode != "missing":
                marker = "AGENTBUS_WAKE_ATTEMPT=attempt-old"
            result = {"result": {"data": [{"turnId": params["turnId"], "item": {
                "type": "userMessage", "content": [{"type": "text", "text": marker}]},
                "startedAtMs": None, "completedAtMs": None}],
                "nextCursor": None, "backwardsCursor": "earlier"}}
    elif method == "thread/resume":
        if item["params"].get("excludeTurns") is not True:
            result = {"error": {"code": 413, "message": "full thread exceeds frame limit"}}
        else:
            result = {"result": {"thread": {"id": item["params"]["threadId"],
                "turns": []}}}
    elif method == "turn/start":
        result = {"result": {"turn": {"id": "turn-new", "status": "inProgress"}}}
    elif method == "turn/interrupt":
        result = ({"error": {"code": 409, "message": "turn already terminal"}}
                  if mode == "terminal-before-error" else {"result": {}})
    else:
        result = {"result": {}}
    if method == "turn/start" and mode == "early":
        print(json.dumps({"method": "turn/completed", "params": {"threadId": "thread-one", "turn": {
            "id": "turn-new", "status": "completed"}}}), flush=True)
    if method == "turn/start" and mode in {"approval-early", "approval-other"}:
        requested_turn = "turn-other" if mode == "approval-other" else "turn-new"
        print(json.dumps({"id": 99, "method": "item/commandExecution/requestApproval",
            "params": {"threadId": "thread-one", "turnId": requested_turn}}), flush=True)
    if method == "turn/interrupt" and mode == "terminal-before-error":
        print(json.dumps({"method": "turn/completed", "params": {"threadId": "thread-one", "turn": {
            "id": "turn-new", "status": "interrupted"}}}), flush=True)
    print(json.dumps({"id": item["id"], **result}), flush=True)
    if method == "turn/start" and mode == "approval":
        print(json.dumps({"id": 99, "method": "item/commandExecution/requestApproval",
            "params": {"threadId": "thread-one", "turnId": "turn-new"}}), flush=True)
    if method == "turn/start" and mode == "approval-grace":
        time.sleep(0.04)
        print(json.dumps({"id": 99, "method": "item/commandExecution/requestApproval",
            "params": {"threadId": "thread-one", "turnId": "turn-new"}}), flush=True)
    if method == "turn/start" and mode == "malformed-after-accept":
        print("{not-json", flush=True)
    if method == "turn/start" and mode == "delayed":
        time.sleep(0.2)
        print(json.dumps({"method": "turn/completed", "params": {"threadId": "thread-one", "turn": {
            "id": "turn-new", "status": "completed"}}}), flush=True)
    if method == "turn/interrupt" and mode == "stall":
        print(json.dumps({"method": "turn/completed", "params": {"threadId": "thread-one", "turn": {
            "id": "turn-new", "status": "interrupted"}}}), flush=True)
    if method == "turn/interrupt" and mode == "malformed-after-accept":
        print(json.dumps({"method": "turn/completed", "params": {"threadId": "thread-one", "turn": {
            "id": "turn-new", "status": "interrupted"}}}), flush=True)
    if method == "turn/interrupt" and mode in {"approval", "approval-early"} and approval_rejected:
        print(json.dumps({"method": "turn/completed", "params": {"threadId": "thread-one", "turn": {
            "id": "turn-new", "status": "interrupted"}}}), flush=True)
    if method == "turn/interrupt" and mode == "approval-grace" and approval_rejected:
        time.sleep(0.12)
        print(json.dumps({"method": "turn/completed", "params": {"threadId": "thread-one", "turn": {
            "id": "turn-new", "status": "interrupted"}}}), flush=True)
    if method == "turn/start" and mode == "approval-other":
        response = json.loads(sys.stdin.readline())
        with calls.open("a") as stream:
            stream.write(json.dumps({"method": "approval-response",
                "error": response.get("error")}) + "\\n")
        print(json.dumps({"method": "turn/completed", "params": {"threadId": "thread-one", "turn": {
            "id": "turn-new", "status": "completed"}}}), flush=True)
    if method == "turn/start" and mode == "failed":
        print(json.dumps({"method": "turn/completed", "params": {"threadId": "thread-one", "turn": {
            "id": "turn-new", "status": "failed"}}}), flush=True)
'''


def host(tmp_path: Path, mode: str) -> CodexAppServer:
    script = tmp_path / "fake_host.py"
    script.write_text(FAKE_HOST)
    return CodexAppServer((sys.executable, str(script), mode,
                           str(tmp_path / "requests.jsonl")), timeout=1)


def requests(tmp_path: Path) -> list[dict]:
    return [json.loads(line) for line in (tmp_path / "requests.jsonl").read_text().splitlines()]


def test_rpc_handshake_read_resume_start_and_history_reconciliation(tmp_path: Path):
    with host(tmp_path, "normal") as rpc:
        assert rpc.read_thread("thread-one")["status"]["type"] == "idle"
        rpc.resume("thread-one")
        assert rpc.start_turn("thread-one", "AGENTBUS_WAKE_ATTEMPT=attempt-new") == "turn-new"
        assert rpc.find_attempt("thread-one", "attempt-old") == ("turn-old", "completed")
        assert rpc.find_attempt("thread-one", "missing") is None


def test_recovery_uses_bounded_pages_instead_of_hydrating_large_thread(tmp_path: Path):
    with host(tmp_path, "large") as rpc:
        assert rpc.find_attempt("thread-one", "attempt-old") == ("turn-old", "completed")
    history_calls = requests(tmp_path)
    assert not any(call["method"] == "thread/read" and
                   call["params"].get("includeTurns") is True for call in history_calls)
    turn_pages = [call for call in history_calls if call["method"] == "thread/turns/list"]
    item_pages = [call for call in history_calls if call["method"] == "thread/items/list"]
    assert turn_pages and item_pages
    assert all(call["params"].get("sortDirection") == "desc" and
               call["params"].get("itemsView") == "notLoaded" and
               0 < call["params"].get("limit", 0) <= 100 for call in turn_pages)
    assert all(call["params"].get("sortDirection") == "asc" and
               call["params"].get("turnId") and
               0 < call["params"].get("limit", 0) <= 100 for call in item_pages)


def test_missing_attempt_marker_fails_closed_after_bounded_pages(tmp_path: Path):
    with host(tmp_path, "missing") as rpc:
        assert rpc.find_attempt("thread-one", "attempt-old") is None
    assert all(call["method"] != "thread/read" or
               call["params"].get("includeTurns") is not True for call in requests(tmp_path))


def test_explicit_rejection_is_distinct_from_uncertain_transport_loss(tmp_path: Path):
    with host(tmp_path, "reject") as rpc:
        with pytest.raises(CodexHostRejected, match="thread is active"):
            rpc.start_turn("thread-one", "wake")
    with host(tmp_path, "drop") as rpc:
        with pytest.raises(TurnStartUncertain):
            rpc.start_turn("thread-one", "wake")


def test_real_subprocess_stays_alive_until_delayed_terminal_turn(tmp_path: Path):
    with host(tmp_path, "delayed") as rpc:
        turn_id = rpc.start_turn("thread-one", "wake")
        assert rpc.proc is not None and rpc.proc.poll() is None
        started = time.monotonic()
        assert rpc.await_turn_terminal("thread-one", turn_id, max_seconds=1) == "completed"
        assert time.monotonic() - started >= 0.15
        assert rpc.proc is not None and rpc.proc.poll() is None


def test_overdue_turn_is_interrupted_before_transport_teardown(tmp_path: Path):
    with host(tmp_path, "stall") as rpc:
        turn_id = rpc.start_turn("thread-one", "wake")
        assert rpc.await_turn_terminal("thread-one", turn_id, max_seconds=0.01) == "interrupted"
        assert rpc.proc is not None and rpc.proc.poll() is None


def test_approval_request_after_acceptance_is_rejected_and_turn_drains_to_terminal(tmp_path: Path):
    with host(tmp_path, "approval") as rpc:
        turn_id = rpc.start_turn("thread-one", "wake")
        assert rpc.await_turn_terminal("thread-one", turn_id, max_seconds=1) == "interrupted"
        assert rpc.proc is not None and rpc.proc.poll() is None
    history_calls = requests(tmp_path)
    methods = [call["method"] for call in history_calls]
    assert methods.index("turn/start") < methods.index("approval-response") < methods.index("turn/interrupt")
    assert next(call for call in history_calls if call["method"] == "approval-response")["error"]


def test_approval_request_before_start_reply_interrupts_exact_accepted_turn(tmp_path: Path):
    with host(tmp_path, "approval-early") as rpc:
        turn_id = rpc.start_turn("thread-one", "wake")
        assert turn_id == "turn-new"
        assert rpc.await_turn_terminal("thread-one", turn_id, max_seconds=1) == "interrupted"
        assert rpc.proc is not None and rpc.proc.poll() is None
    history_calls = requests(tmp_path)
    methods = [call["method"] for call in history_calls]
    assert methods.index("turn/start") < methods.index("approval-response") < methods.index("turn/interrupt")
    interrupt = next(call for call in history_calls if call["method"] == "turn/interrupt")
    assert interrupt["params"] == {"threadId": "thread-one", "turnId": "turn-new"}


def test_approval_request_for_other_turn_cannot_interrupt_current_turn(tmp_path: Path):
    with host(tmp_path, "approval-other") as rpc:
        turn_id = rpc.start_turn("thread-one", "wake")
        assert rpc.await_turn_terminal("thread-one", turn_id, max_seconds=1) == "completed"
    history_calls = requests(tmp_path)
    assert any(call["method"] == "approval-response" and call["error"] for call in history_calls)
    assert all(call["method"] != "turn/interrupt" for call in history_calls)


def test_approval_near_deadline_requests_exact_interrupt_only_once(tmp_path: Path):
    with host(tmp_path, "approval-grace") as rpc:
        turn_id = rpc.start_turn("thread-one", "wake")
        assert rpc.await_turn_terminal("thread-one", turn_id, max_seconds=0.1) == "interrupted"
        assert rpc.proc is not None and rpc.proc.poll() is None
        time.sleep(0.05)
    history_calls = requests(tmp_path)
    interrupts = [call for call in history_calls if call["method"] == "turn/interrupt"]
    assert len(interrupts) == 1
    assert interrupts[0]["params"] == {"threadId": "thread-one", "turnId": "turn-new"}


def test_terminal_notification_before_interrupt_error_wins(tmp_path: Path):
    with host(tmp_path, "terminal-before-error") as rpc:
        turn_id = rpc.start_turn("thread-one", "wake")
        assert rpc.await_turn_terminal("thread-one", turn_id, max_seconds=0.01) == "interrupted"
        assert rpc.proc is not None and rpc.proc.poll() is None
    interrupts = [call for call in requests(tmp_path) if call["method"] == "turn/interrupt"]
    assert len(interrupts) == 1
    assert interrupts[0]["params"] == {"threadId": "thread-one", "turnId": "turn-new"}


def test_malformed_frame_after_acceptance_drains_exact_turn_before_transport_close(tmp_path: Path):
    with host(tmp_path, "malformed-after-accept") as rpc:
        turn_id = rpc.start_turn("thread-one", "wake")
        assert rpc.await_turn_terminal("thread-one", turn_id, max_seconds=1) == "interrupted"
        assert rpc.proc is not None and rpc.proc.poll() is None
    interrupts = [call for call in requests(tmp_path) if call["method"] == "turn/interrupt"]
    assert len(interrupts) == 1
    assert interrupts[0]["params"] == {"threadId": "thread-one", "turnId": "turn-new"}


@pytest.mark.parametrize("mode,expected", [("early", "completed"), ("failed", "failed")])
def test_terminal_notification_is_captured_before_or_after_start_reply(tmp_path: Path, mode, expected):
    with host(tmp_path, mode) as rpc:
        turn_id = rpc.start_turn("thread-one", "wake")
        assert rpc.await_turn_terminal("thread-one", turn_id, max_seconds=1) == expected


@pytest.mark.parametrize("foreign_thread", [None, "", "thread-other"])
def test_terminal_observation_requires_exact_thread_and_turn(monkeypatch, foreign_thread):
    rpc = CodexAppServer()
    foreign = {"turn": {"id": "turn-same", "status": "completed"}}
    if foreign_thread is not None:
        foreign['threadId'] = foreign_thread
    rpc._observe_terminal({"method": "turn/completed", "params": foreign})
    received = []
    def own_terminal(_deadline):
        received.append(True)
        return {"method": "turn/completed", "params": {"threadId": "thread-one",
                "turn": {"id": "turn-same", "status": "interrupted"}}}
    monkeypatch.setattr(rpc, '_receive', own_terminal)
    assert rpc._terminal_until('thread-one', 'turn-same', time.monotonic()+1) == 'interrupted'
    assert received == [True]
    if foreign_thread == 'thread-other':
        assert rpc._terminal_until('thread-other', 'turn-same', time.monotonic()+1) == 'completed'
        assert received == [True]


def _history_rpc(monkeypatch, turns, entries):
    rpc = CodexAppServer()
    calls = []

    def request(method, params, **_kwargs):
        calls.append((method, params))
        if method == 'thread/turns/list':
            return {'data': turns, 'nextCursor': None}
        assert method == 'thread/items/list'
        return {'data': entries[params['turnId']], 'nextCursor': None}

    monkeypatch.setattr(rpc, 'request', request)
    return rpc, calls


def _history_item(turn='turn-one', text='AGENTBUS_WAKE_ATTEMPT=attempt-one', **metadata):
    return {'turnId': turn, 'item': {'type': 'userMessage',
            'content': [{'type': 'text', 'text': text}], **metadata}}


@pytest.mark.parametrize('case', ['prefix', 'quoted', 'metadata', 'nontext'])
def test_history_marker_requires_exact_text_identity(monkeypatch, case):
    entry = _history_item()
    if case == 'prefix':
        entry['item']['content'][0]['text'] += '-different-attempt'
    elif case == 'quoted':
        entry['item']['content'][0]['text'] = 'Observed ' + entry['item']['content'][0]['text']
    elif case == 'metadata':
        entry = _history_item(text='ordinary message', diagnostic='AGENTBUS_WAKE_ATTEMPT=attempt-one')
    else:
        entry['item']['content'][0]['type'] = 'image'
    rpc, _ = _history_rpc(monkeypatch, [{'id': 'turn-one', 'status': 'completed'}], {'turn-one': [entry]})
    assert rpc.find_attempt('thread-one', 'attempt-one') is None


def test_history_item_cannot_supply_another_turns_identity(monkeypatch):
    rpc, _ = _history_rpc(monkeypatch, [{'id': 'turn-one', 'status': 'completed'}],
                          {'turn-one': [_history_item(turn='foreign-turn')]})
    with pytest.raises(CodexHostError):
        rpc.find_attempt('thread-one', 'attempt-one')


@pytest.mark.parametrize('second_id,second_status', [('turn-two', 'completed'), ('turn-one', 'failed')])
def test_history_recovery_rejects_multiple_or_contradictory_matches(monkeypatch, second_id, second_status):
    turns = [{'id': 'turn-one', 'status': 'completed'}, {'id': second_id, 'status': second_status}]
    rpc, _ = _history_rpc(monkeypatch, turns,
                          {key: [_history_item(turn=key)] for key in ['turn-one', second_id]})
    with pytest.raises(CodexHostError):
        rpc.find_attempt('thread-one', 'attempt-one')


@pytest.mark.parametrize('oversized', ['turns', 'items'])
def test_history_recovery_enforces_requested_population_bounds(monkeypatch, oversized):
    turns = [{'id': f'turn-{i}', 'status': 'completed'} for i in range(9 if oversized == 'turns' else 1)]
    entries = {t['id']: [_history_item(turn=t['id'], text='ordinary')
                         for _ in range(9 if oversized == 'items' else 1)] for t in turns}
    rpc, calls = _history_rpc(monkeypatch, turns, entries)
    with pytest.raises(CodexHostError):
        rpc.find_attempt('thread-one', 'attempt-one')
    assert len(calls) <= 2


def test_history_recovery_follows_empty_continuation_before_settling(monkeypatch):
    rpc = CodexAppServer()

    def request(method, params, **_kwargs):
        if method == 'thread/turns/list':
            return ({'data': [], 'nextCursor': 'next'} if 'cursor' not in params else
                    {'data': [{'id': 'turn-one', 'status': 'completed'}], 'nextCursor': None})
        return {'data': [_history_item()], 'nextCursor': None}

    monkeypatch.setattr(rpc, 'request', request)
    assert rpc.find_attempt('thread-one', 'attempt-one') == ('turn-one', 'completed')


def test_history_budget_exhaustion_does_not_claim_complete_recovery(monkeypatch):
    rpc = CodexAppServer()
    calls = []

    def request(method, params, **_kwargs):
        calls.append((method, params))
        if method == 'thread/turns/list':
            return {'data': [{'id': 'turn-one', 'status': 'completed'}], 'nextCursor': str(len(calls))}
        return {'data': [_history_item()], 'nextCursor': None}

    monkeypatch.setattr(rpc, 'request', request)
    with pytest.raises(CodexHostError):
        rpc.find_attempt('thread-one', 'attempt-one')
    assert len(calls) <= 51


@pytest.mark.parametrize('turn_id', ['', '   '])
def test_empty_start_identity_remains_unknown_acceptance(monkeypatch, turn_id):
    rpc = CodexAppServer()
    monkeypatch.setattr(rpc, 'request', lambda *_args: {'turn': {'id': turn_id, 'status': 'inProgress'}})
    with pytest.raises(TurnStartUncertain):
        rpc.start_turn('thread-one', 'original request')


def test_history_requests_share_one_existing_rpc_deadline(monkeypatch):
    from types import SimpleNamespace

    import src.agentbus_codex_rpc_client as module

    rpc = CodexAppServer(timeout=1)
    clock = [0.0]
    sent = {}
    monkeypatch.setattr(module, 'time', SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(rpc, '_send', lambda frame, **_kwargs: sent.update(frame))

    def receive(deadline):
        if clock[0] + 0.6 > deadline:
            clock[0] = deadline
            raise CodexHostError('bounded receive timed out')
        clock[0] += 0.6
        data = ([{'id': 'turn-one', 'status': 'completed'}] if sent['method'] == 'thread/turns/list'
                else [_history_item()])
        return {'id': sent['id'], 'result': {'data': data, 'nextCursor': None}}

    monkeypatch.setattr(rpc, '_receive', receive)
    with pytest.raises(CodexHostError):
        rpc.find_attempt('thread-one', 'attempt-one')
    assert clock[0] <= 1


def test_request_deadline_includes_blocked_outbound_pipe():
    """A host that stops reading cannot strand recovery before receive starts."""
    import os
    import threading
    from types import SimpleNamespace

    read_fd, write_fd = os.pipe()
    writer = os.fdopen(write_fd, 'wb', buffering=0)
    rpc = CodexAppServer(timeout=0.05)
    rpc.proc = SimpleNamespace(stdin=writer)
    outcomes = []

    def submit():
        try:
            rpc.request('thread/items/list', {'fixture': 'x' * 262144})
        except Exception as exc:
            outcomes.append(exc)

    worker = threading.Thread(target=submit, daemon=True)
    try:
        worker.start()
        worker.join(timeout=1)
        assert not worker.is_alive(), 'outbound send exceeded the existing RPC budget'
        assert len(outcomes) == 1 and isinstance(outcomes[0], CodexHostError)
        assert 'send' in str(outcomes[0]) and 'timed out' in str(outcomes[0])
    finally:
        # Closing the unused read endpoint also releases a deliberately broken
        # blocking-write mutation; no helper process or leaked thread survives.
        os.close(read_fd)
        worker.join(timeout=1)
        writer.close()
        rpc.proc = None
    assert not worker.is_alive()


@pytest.mark.parametrize('malformed', [None, {'type': 'userMessage', 'content': None},
                                       {'type': 'userMessage', 'content': [None]},
                                       {'type': 'userMessage', 'content': [{'type': 'text'}]}])
def test_matching_history_cannot_hide_malformed_population(monkeypatch, malformed):
    rpc, _ = _history_rpc(monkeypatch, [{'id': 'turn-one', 'status': 'completed'}],
                          {'turn-one': [_history_item(), {'turnId': 'turn-one', 'item': malformed}]})
    with pytest.raises(CodexHostError):
        rpc.find_attempt('thread-one', 'attempt-one')


def test_expired_deadline_cannot_consume_buffered_notifications(monkeypatch):
    from types import SimpleNamespace

    import src.agentbus_codex_rpc_client as module

    rpc = CodexAppServer()
    rpc.proc = SimpleNamespace(stdout=object())
    rpc.buffer = bytearray(b'{"method":"old/notification"}\n')
    monkeypatch.setattr(module, 'time', SimpleNamespace(monotonic=lambda: 2.0))
    with pytest.raises(CodexHostError, match='timed out'):
        rpc._receive(1.0)
    assert rpc.buffer == b'{"method":"old/notification"}\n'
    assert rpc._receive(3.0) == {'method': 'old/notification'}


def test_server_request_rejection_retains_original_rpc_deadline(monkeypatch):
    rpc = CodexAppServer()
    sent = []
    monkeypatch.setattr(rpc, '_send', lambda frame, **kwargs: sent.append((frame, kwargs)))
    rpc._reject_server_request({'id': 99, 'params': {}}, deadline=1.25)
    assert sent[0][1] == {'deadline': 1.25}
    assert sent[0][0]['error']['code'] == -32601


def test_execution_reservation_cannot_drain_replacement_input(monkeypatch):
    old = CodexAppServer()
    stale = old._reserve("thread-one")
    stale.turn = "shared"
    rpc = CodexAppServer()
    current = rpc._reserve("thread-one")
    current.turn = "shared"
    frame = {"method": "turn/completed", "params": {"threadId": "thread-one",
             "turn": {"id": "shared", "status": "completed"}}}
    unread = [frame]
    writes = []
    monkeypatch.setattr(rpc, "_receive", lambda _: unread.pop())
    monkeypatch.setattr(rpc, "request", lambda *a: writes.append(a))
    with pytest.raises(CodexHostError, match="Stale"):
        rpc._observe_terminal(frame, stale)
    with pytest.raises(CodexHostError, match="Stale"):
        rpc._terminal_until("thread-one", "shared", time.monotonic() + 1, stale)
    with pytest.raises(CodexHostError, match="Stale"):
        rpc._request_interrupt("thread-one", "shared", stale)
    assert unread == [frame] and not writes and not rpc.terminal_turns
    assert rpc._terminal_until("thread-one", "shared", time.monotonic() + 1, current) == "completed"
    with pytest.raises(CodexHostError, match="Stale"):
        rpc._observe_terminal(frame, current)


def test_execution_reservation_never_waits_or_reopens(monkeypatch):
    rpc = CodexAppServer()
    with rpc._reservation:
        with pytest.raises(CodexHostError, match="busy"):
            rpc._reserve("thread-one")
    def fail(*args):
        assert not rpc._reservation.locked()
        raise CodexHostError("response lost")
    monkeypatch.setattr(rpc, "request", fail)
    with pytest.raises(TurnStartUncertain):
        rpc.start_turn("thread-one", "message")
    assert rpc._execution.closed
    with pytest.raises(CodexHostError, match="fresh transport"):
        rpc.start_turn("thread-one", "replacement")


def test_replacement_during_observation_blocks_terminal_handoff():
    rpc = CodexAppServer()
    current = rpc._reserve("thread-one")
    current.turn = "shared"
    rpc.set_turn_observer(lambda *_: setattr(current, "closed", True))
    with pytest.raises(CodexHostError, match="Stale"):
        rpc._observe_terminal({"method": "turn/completed", "params": {"threadId": "thread-one",
                              "turn": {"id": "shared", "status": "completed"}}}, current)
    assert not rpc.terminal_turns


def test_internal_start_write_error_has_unknown_outcome(monkeypatch):
    rpc = CodexAppServer()
    monkeypatch.setattr(rpc, "_send", lambda *args, **kwargs: None)
    monkeypatch.setattr(rpc, "_receive", lambda _: {"id": 1, "error": {"code": -32603, "message": "write failed"}})
    with pytest.raises(TurnStartUncertain):
        rpc.start_turn("thread", "input")
    assert rpc._execution.closed


def test_stale_worker_cannot_sample_buffer_or_interrupt(monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace

    rpc = CodexAppServer()
    current = rpc._reserve("thread")
    current.turn = "shared"
    rpc.proc = SimpleNamespace(stdout=object())
    raw = b'{"method":"turn/started"}\n'
    rpc.buffer = bytearray(raw)
    writes = []
    monkeypatch.setattr(rpc, "request", lambda *args: writes.append(args))
    with ThreadPoolExecutor(max_workers=1) as pool:
        assert pool.submit(threading.current_thread).result() is not current.worker
        with pytest.raises(CodexHostError, match="Stale"):
            pool.submit(rpc._receive, time.monotonic() + 1).result()
        with pytest.raises(CodexHostError, match="Stale"):
            pool.submit(rpc._request_interrupt, "thread", "shared", current).result()
    assert rpc.buffer == raw and not writes


def test_reused_turn_start_blocks_interrupt_and_terminal(monkeypatch):
    rpc = CodexAppServer()
    execution = rpc._reserve("thread")
    execution.turn = "shared"
    frame = {"method": "turn/started", "params": {"threadId": "thread",
             "turn": {"id": "shared", "status": "inProgress"}}}
    writes = []
    monkeypatch.setattr(rpc, "request", lambda *args: writes.append(args))
    rpc._observe_terminal(frame, execution)
    with pytest.raises(CodexHostError, match="Repeated"):
        rpc._observe_terminal(frame, execution)
    with pytest.raises(CodexHostError, match="Stale"):
        rpc._request_interrupt("thread", "shared", execution)
    assert not writes and not rpc.terminal_turns


@pytest.mark.parametrize("case", ["duplicate", "collision", "repeat", "multipart", "substitution", "reused_turn"])
def test_recovery_requires_one_exact_submission(monkeypatch, case):
    import hashlib

    marker = "AGENTBUS_WAKE_ATTEMPT=attempt-one"
    digest = hashlib.sha256(marker.encode()).hexdigest()
    turns = [{"id": "turn-one", "status": "completed"}]
    entries = [_history_item(id="native")]
    rpc, _ = _history_rpc(monkeypatch, turns, {"turn-one": entries})
    assert rpc.find_attempt("thread-one", "attempt-one", digest=digest) == ("turn-one", "completed")
    if case == "duplicate":
        entries.append(_history_item(id="another"))
    elif case == "collision":
        entries.append(_history_item(id="native", text="different"))
    elif case == "repeat":
        entries[0] = _history_item(text=marker + "\n" + marker)
    elif case == "multipart":
        entries[0]["item"]["content"].append({"type": "text", "text": "unrelated"})
    elif case == "substitution":
        entries[0] = _history_item(text=marker + "\nchanged instruction")
    else:
        turns.append(dict(turns[0]))
    with pytest.raises(CodexHostError):
        rpc.find_attempt("thread-one", "attempt-one", digest=digest)


def test_dedicated_transport_closes_and_never_probes_dormant_clients(tmp_path):
    with host(tmp_path, "normal") as rpc:
        child = rpc.proc
        with pytest.raises(CodexHostError):
            rpc.__enter__()
        rpc.read_thread("thread-one")
    assert child.poll() is not None and child.stdin.closed and child.stdout.closed
    assert [item["method"] for item in requests(tmp_path)] == ["initialize", "thread/read"]


def test_unconfirmed_child_drain_is_not_success():
    import subprocess
    from unittest.mock import Mock

    from src.agentbus_codex_rpc_client import TurnCompletionUncertain

    rpc = CodexAppServer()
    child = Mock()
    child.poll.return_value = None
    child.wait.side_effect = subprocess.TimeoutExpired("fixture", 2)
    rpc.proc = child
    with pytest.raises(TurnCompletionUncertain, match="drain unconfirmed"):
        rpc.__exit__()
    assert child.wait.call_count == 2 and rpc.proc is child
    child.kill.assert_called_once()
    child.stdout.close.assert_called_once()
