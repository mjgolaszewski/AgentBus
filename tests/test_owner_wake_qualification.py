"""Characterize released adapter boundaries; these are not AHP provider proofs."""

import json

import pytest
from test_codex_wake_client import message, put
from test_codex_wake_client import setup as setup

from src import agentbus_codex_wake_client as wake
from src.agentbus_codex_rpc_client import CodexHostError, CodexHostRejected, TurnCompletionUncertain, TurnStartUncertain


def test_idle_observation_does_not_supply_atomic_admission(setup, monkeypatch):
    """A racing owner can accept input: the adapter has no idle epoch argument."""
    values, identity, profile, path, host = setup
    wake.bind(values, identity, "thread-one", lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))
    original_start = host.start_turn

    def intervening_user_turn(thread_id, prompt):
        # Race after the final owner observation. The separate resume-dispatch
        # regression covers work that the adapter can observe before this gap.
        host.state = "active"
        return original_start(thread_id, prompt)

    monkeypatch.setattr(host, "start_turn", intervening_user_turn)
    result = wake.run_once(values, identity, live=True, host_factory=lambda: host)
    assert host.state == "active" and len(host.prompts) == 1
    assert result["status"] == "turn_completed"
    assert profile.get("ack_cursor", 0) == 0


@pytest.mark.parametrize("reason", ["turn is finishing", "permissions changed on resume"])
def test_owner_rejection_never_promotes_input_to_acknowledgement(setup, reason):
    values, identity, profile, path, host = setup
    wake.bind(values, identity, "thread-one", lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))
    host.failure = CodexHostRejected(reason)
    result = wake.run_once(values, identity, live=True, host_factory=lambda: host)
    assert result["status"] == "turn_rejected"
    assert not any(name == "terminal" for name, _ in host.calls)
    state = json.loads(wake._state_path(values, profile["chat_id"]).read_text())
    assert state["last_attempt"]["state"] == "rejected"
    assert profile.get("ack_cursor", 0) == 0


def test_restart_after_lost_start_response_preserves_original_attempt(setup):
    values, identity, profile, path, host = setup
    wake.bind(values, identity, "thread-one", lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))
    host.failure = TurnStartUncertain("managed server restarted after possible acceptance")
    first = wake.run_once(values, identity, live=True, host_factory=lambda: host)
    state_path = wake._state_path(values, profile["chat_id"])
    original = json.loads(state_path.read_text())["last_attempt"]
    replacement = type(host)()
    replacement.found = None
    second = wake.run_once(values, identity, live=True, host_factory=lambda: replacement)
    assert first["status"] == second["status"] == "uncertain"
    assert json.loads(state_path.read_text())["last_attempt"] == original
    assert not replacement.prompts
    assert not any(name in {"resume", "start"} for name, _ in replacement.calls)
    assert profile.get("ack_cursor", 0) == 0


@pytest.mark.parametrize("attempt_state", ["starting", "uncertain", "accepted"])
def test_reconciliation_cannot_replace_retained_turn_identity(setup, monkeypatch, attempt_state):
    """A different recovered turn cannot settle or replay an already identified turn."""
    values, identity, profile, path, host = setup
    wake.bind(values, identity, "thread-one", lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))

    def lost_completion(*_args, **_kwargs):
        raise TurnCompletionUncertain("accepted turn has no terminal observation")

    monkeypatch.setattr(host, "await_turn_terminal", lost_completion)
    assert wake.run_once(values, identity, live=True, host_factory=lambda: host)["status"] == "turn_completion_unobserved"
    state_path = wake._state_path(values, profile["chat_id"])
    before = json.loads(state_path.read_text())
    assert before["last_attempt"]["turn_id"] == "turn-one"
    before["last_attempt"]["state"] = attempt_state
    if attempt_state == "accepted":
        before["last_fingerprint"] = before["last_attempt"]["fingerprint"]
    state_path.write_text(json.dumps(before))
    host.found = ("unrelated-turn", "completed")
    host.calls.clear()
    monkeypatch.setattr(host, "await_turn_terminal", lambda *_args, **_kwargs: "completed")
    monkeypatch.setattr(wake, "_rate_result", lambda _state: None)
    hosts = [host]

    for check in range(2):
        result = wake.run_once(values, identity, live=True, host_factory=lambda: host)
        assert result["status"] == "uncertain"
        after = json.loads(state_path.read_text())
        assert after["last_attempt"]["state"] in {attempt_state, "uncertain"}
        assert {**after["last_attempt"], "state": attempt_state} == before["last_attempt"]
        assert after["last_fingerprint"] == before["last_fingerprint"]
        assert after["wake_epoch"] == before["wake_epoch"]
        assert after["wake_history"] == before["wake_history"]
        assert after["same_fingerprint_retries"] == before["same_fingerprint_retries"]
        assert after["wake_intent"]["state"] == "uncertain"
        assert after["wake_intent"]["candidate_ids"] == ["MESSAGE:1"]
        if check == 0:
            put(path, profile, message(2))
            host = type(host)()
            host.found = ("unrelated-turn", "completed")
            hosts.append(host)
    assert [call for instance in hosts for call in instance.calls] == [("find", "thread-one"), ("find", "thread-one")]
    assert sum(len(instance.prompts) for instance in hosts) == 1
    assert profile.get("ack_cursor", 0) == 0


@pytest.mark.parametrize("retained_turn", [False, True])
def test_reconciliation_preserves_matching_or_previously_unknown_turn(setup, monkeypatch, retained_turn):
    """Known matching identity and an unknown start retain their existing recovery path."""
    values, identity, profile, path, host = setup
    wake.bind(values, identity, "thread-one", lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))
    if retained_turn:
        def lost_completion(*_args, **_kwargs):
            raise TurnCompletionUncertain("accepted turn has no terminal observation")
        monkeypatch.setattr(host, "await_turn_terminal", lost_completion)
    else:
        host.failure = TurnStartUncertain("start response lost")
    wake.run_once(values, identity, live=True, host_factory=lambda: host)
    state_path = wake._state_path(values, profile["chat_id"])
    before = json.loads(state_path.read_text())
    assert before["last_attempt"]["turn_id"] == ("turn-one" if retained_turn else None)
    host.found = ("turn-one", "completed")
    host.calls.clear()
    result = wake.run_once(values, identity, live=True, host_factory=lambda: host)
    after = json.loads(state_path.read_text())
    assert result["status"] == "already_woken"
    assert after["last_attempt"]["attempt_id"] == before["last_attempt"]["attempt_id"]
    assert after["last_attempt"]["turn_id"] == "turn-one"
    assert after["last_attempt"]["state"] == "completed"
    assert after["last_attempt"]["candidate_ids"] == ["MESSAGE:1"]
    assert host.calls == [("find", "thread-one")]
    assert len(host.prompts) == 1
    assert profile.get("ack_cursor", 0) == 0


@pytest.mark.parametrize("history", ["absent", "unknown", "queued", "inProgress", "unavailable"])
def test_accepted_crash_cannot_replay_with_unresolved_history_and_new_mail(setup, monkeypatch, history):
    """Restart must reconcile persisted acceptance even before last_fingerprint was saved."""
    values, identity, profile, path, host = setup
    wake.bind(values, identity, "thread-one", lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))

    def crash_after_acceptance(*_args, **_kwargs):
        raise RuntimeError("simulated client crash after persisted acceptance")

    monkeypatch.setattr(host, "await_turn_terminal", crash_after_acceptance)
    with pytest.raises(RuntimeError, match="simulated client crash"):
        wake.run_once(values, identity, live=True, host_factory=lambda: host)
    state_path = wake._state_path(values, profile["chat_id"])
    original = json.loads(state_path.read_text())
    assert original["last_attempt"]["state"] == "accepted"
    assert original["last_attempt"]["turn_id"] == "turn-one"
    assert original["last_fingerprint"] is None
    monkeypatch.setattr(wake, "profile_session_token", lambda _profile: "fake-session-proof")
    monkeypatch.setattr(wake, "_worker_pid", lambda _path: 123)
    monkeypatch.setattr(wake, "worker_running", lambda _path: True)
    raw_state = state_path.read_bytes()
    assert wake.status({**values, "AGENTBUS_API_TOKEN": "fake"}, identity)["reason"] == "wake_attempt_unresolved"
    assert state_path.read_bytes() == raw_state
    monkeypatch.setattr(wake, "_rate_result", lambda _state: None)

    for cursor in (2, 3):
        put(path, profile, message(cursor))
        replacement = type(host)()
        if history == "unavailable":
            def unavailable(thread_id, _attempt_id, *, digest=None):
                replacement.calls.append(("find", thread_id))
                raise CodexHostError("history is unavailable")
            monkeypatch.setattr(replacement, "find_attempt", unavailable)
        else:
            replacement.found = None if history == "absent" else ("turn-one", history)
        result = wake.run_once(values, identity, live=True, host_factory=lambda: replacement)
        after = json.loads(state_path.read_text())
        assert result["status"] == "uncertain"
        for field in ("attempt_id", "turn_id", "candidate_ids", "fingerprint", "wake_epoch", "observed_at"):
            assert after["last_attempt"][field] == original["last_attempt"][field]
        assert after["last_attempt"]["state"] in {"accepted", "uncertain"}
        assert after["wake_intent"]["candidate_ids"] == ["MESSAGE:1"]
        for field in ("wake_epoch", "wake_history", "same_fingerprint_retries"):
            assert after[field] == original[field]
        assert replacement.calls == [("find", "thread-one")]
        assert not replacement.prompts
    assert len(host.prompts) == 1
    assert profile.get("ack_cursor", 0) == 0


@pytest.mark.parametrize("history", ["unknown", "inProgress"])
def test_recovered_nonterminal_start_cannot_fall_through_to_new_mail(setup, monkeypatch, history):
    """Discovering an accepted turn is insufficient evidence to admit another one."""
    values, identity, profile, path, host = setup
    wake.bind(values, identity, "thread-one", lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))
    host.failure = TurnStartUncertain("start response lost")
    assert wake.run_once(values, identity, live=True, host_factory=lambda: host)["status"] == "uncertain"
    state_path = wake._state_path(values, profile["chat_id"])
    original = json.loads(state_path.read_text())
    assert original["last_attempt"]["turn_id"] is None
    monkeypatch.setattr(wake, "_rate_result", lambda _state: None)

    for cursor in (2, 3):
        put(path, profile, message(cursor))
        replacement = type(host)()
        replacement.found = ("recovered-turn", history)
        result = wake.run_once(values, identity, live=True, host_factory=lambda: replacement)
        after = json.loads(state_path.read_text())
        assert result["status"] == "uncertain"
        assert after["last_attempt"]["attempt_id"] == original["last_attempt"]["attempt_id"]
        assert after["last_attempt"]["turn_id"] == "recovered-turn"
        assert after["last_attempt"]["candidate_ids"] == ["MESSAGE:1"]
        assert after["wake_intent"]["candidate_ids"] == ["MESSAGE:1"]
        assert after["wake_epoch"] == original["wake_epoch"]
        assert after["wake_history"] == [original["last_attempt"]["observed_at"]]
        assert replacement.calls == [("find", "thread-one")]
        assert not replacement.prompts
    assert len(host.prompts) == 1
    assert profile.get("ack_cursor", 0) == 0


def test_accepted_crash_recovers_terminal_before_one_bounded_followup(setup, monkeypatch):
    values, identity, profile, path, host = setup
    wake.bind(values, identity, "thread-one", lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))

    def crash_after_acceptance(*_args, **_kwargs):
        raise RuntimeError("simulated client crash after persisted acceptance")

    monkeypatch.setattr(host, "await_turn_terminal", crash_after_acceptance)
    with pytest.raises(RuntimeError, match="simulated client crash"):
        wake.run_once(values, identity, live=True, host_factory=lambda: host)
    state_path = wake._state_path(values, profile["chat_id"])
    original = json.loads(state_path.read_text())
    replacement = type(host)()
    replacement.found = ("turn-one", "completed")
    monkeypatch.setattr(wake, "_rate_result", lambda _state: None)
    recovered = wake.run_once(values, identity, live=True, host_factory=lambda: replacement)
    after = json.loads(state_path.read_text())
    assert recovered["status"] == "already_woken"
    assert after["last_attempt"]["attempt_id"] == original["last_attempt"]["attempt_id"]
    assert after["last_attempt"]["state"] == "completed"
    assert replacement.calls == [("find", "thread-one")]
    assert not replacement.prompts
    assert wake.run_once(values, identity, live=True, host_factory=lambda: replacement)["status"] == "turn_completed"
    assert wake.run_once(values, identity, live=True, host_factory=lambda: replacement)["status"] == "pending_after_followup"
    assert len(host.prompts) == len(replacement.prompts) == 1
    assert profile.get("ack_cursor", 0) == 0


@pytest.mark.parametrize('boundary', ['read', 'resume'])
@pytest.mark.parametrize('change', ['stop', 'foreign', 'policy', 'unavailable'])
def test_dispatch_rechecks_exact_session_at_each_effect(setup, monkeypatch, boundary, change):
    values, identity, profile, path, host = setup
    wake.bind(values, identity, 'thread-one', lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))
    changed = False

    def presence(*_args, **_kwargs):
        if changed and change == 'unavailable':
            raise wake.ClientError('service observation unavailable')
        return {'session_id': profile['participation']['session_id'], 'chat_id': profile['chat_id'],
                'route': 'agentbus:foreign' if changed and change == 'foreign' else identity,
                'state': 'stopped' if changed and change == 'stop' else 'active_compliant',
                **({'effective_policy_revision': 'new', 'acknowledged_policy_revision': 'old'}
                   if changed and change == 'policy' else {})}

    monkeypatch.setattr(wake, 'api', presence)
    method = 'read_thread' if boundary == 'read' else 'resume'
    original = getattr(host, method)

    def crossing(*args):
        nonlocal changed
        result = original(*args)
        changed = True
        return result

    monkeypatch.setattr(host, method, crossing)
    result = wake.run_once(values, identity, live=True, host_factory=lambda: host)
    assert result['status'] in {'session_stopped', 'service_identity_mismatch',
                                'control_projection_pending', 'service_unavailable'}
    assert not host.prompts
    if boundary == 'read':
        assert not any(name == 'resume' for name, _ in host.calls)
    binding = wake._load(wake._state_path(values, profile['chat_id']))
    assert binding['wake_epoch'] == 0 and binding['last_attempt'] is None
    assert profile.get('ack_cursor', 0) == 0


def test_workspace_revocation_before_resume_blocks_implicit_dispatch(setup, monkeypatch):
    values, identity, profile, path, host = setup
    wake.bind(values, identity, 'thread-one', lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))
    read = host.read_thread

    def revoke(thread_id):
        result = read(thread_id)
        wake.set_workspace_enabled(values, False)
        return result

    monkeypatch.setattr(host, 'read_thread', revoke)
    result = wake.run_once(values, identity, live=True, host_factory=lambda: host)
    assert result['status'] == 'workspace_disabled'
    assert not any(name in {'resume', 'start'} for name, _ in host.calls)


def test_resume_that_dispatches_existing_work_cannot_start_another_turn(setup, monkeypatch):
    values, identity, profile, path, host = setup
    wake.bind(values, identity, 'thread-one', lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))
    resume = host.resume

    def discharge(thread_id):
        resume(thread_id)
        host.state = 'active'

    monkeypatch.setattr(host, 'resume', discharge)
    result = wake.run_once(values, identity, live=True, host_factory=lambda: host)
    assert result['status'] == 'thread_active' and not host.prompts
    assert profile.get('ack_cursor', 0) == 0


def test_accepted_attempt_blocks_rebind_before_observer_initialization(setup, monkeypatch):
    values, identity, profile, path, host = setup
    wake.bind(values, identity, 'thread-one', lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))
    def crash(*_args, **_kwargs):
        raise RuntimeError('crash')

    monkeypatch.setattr(host, 'await_turn_terminal', crash)
    with pytest.raises(RuntimeError, match='crash'):
        wake.run_once(values, identity, live=True, host_factory=lambda: host)
    binding_path = wake._state_path(values, profile['chat_id'])
    before = binding_path.read_bytes()
    host.calls.clear()
    initialized = []

    def factory():
        initialized.append(True)
        return host

    with pytest.raises(wake.ClientError):
        wake.bind(values, identity, 'thread-two', factory)
    assert binding_path.read_bytes() == before and not host.calls and not initialized


def test_rebinding_cannot_reset_accepted_wake_budget(setup):
    values, identity, profile, path, host = setup
    wake.bind(values, identity, 'thread-one', lambda: host)
    binding_path = wake._state_path(values, profile['chat_id'])
    binding = wake._load(binding_path)
    binding['wake_history'] = [wake._now()] * wake.MAX_WAKES_PER_HOUR
    wake._save(binding_path, binding)
    wake.bind(values, identity, 'thread-two', lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))
    result = wake.run_once(values, identity, live=True, host_factory=lambda: host)
    assert result['status'] == 'wake_rate_limited' and not host.prompts


@pytest.mark.parametrize('attempt_state', ['starting', 'uncertain', 'accepted'])
def test_readiness_keeps_unresolved_attempt_after_candidates_disappear(setup, monkeypatch, attempt_state):
    values, identity, profile, path, host = setup
    wake.bind(values, identity, 'thread-one', lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))
    host.failure = TurnStartUncertain('response lost')
    assert wake.run_once(values, identity, live=True, host_factory=lambda: host)['status'] == 'uncertain'
    binding_path = wake._state_path(values, profile['chat_id'])
    binding = wake._load(binding_path)
    binding['last_attempt']['state'] = attempt_state
    wake._save(binding_path, binding)
    profile['ack_cursor'] = 1
    monkeypatch.setattr(wake, '_worker_pid', lambda _path: 1234)
    monkeypatch.setattr(wake, 'worker_running', lambda _path: True)
    before = binding_path.read_bytes()
    calls = list(host.calls)
    values['AGENTBUS_API_TOKEN'] = 'shared'
    profile['participation']['session_secret'] = 'session-proof'
    result = wake.status(values, identity)
    assert result['eligible'] == []
    assert result['wake_readiness'] == 'deferred' and result['reason'] == 'wake_attempt_unresolved'
    assert binding_path.read_bytes() == before and host.calls == calls


@pytest.mark.parametrize('field,foreign', [('channel', 'CFOREIGN'), ('inbox_id', 'foreign-inbox'),
                                          ('service_url', 'http://127.0.0.1:9999'),
                                          ('session_id', 'foreign-session')])
def test_foreign_binding_is_rejected_before_host_observation(setup, field, foreign):
    values, identity, profile, path, host = setup
    wake.bind(values, identity, 'thread-one', lambda: host)
    binding_path = wake._state_path(values, profile['chat_id'])
    binding = wake._load(binding_path)
    binding[field] = foreign
    wake._save(binding_path, binding)
    before = binding_path.read_bytes()
    host.calls.clear()
    initialized = []

    def factory():
        initialized.append(True)
        return host

    with pytest.raises(wake.ClientError):
        wake.bind(values, identity, 'thread-two', factory)
    assert binding_path.read_bytes() == before and not host.calls and not initialized


def test_empty_view_cannot_settle_uncertain_attempt(setup):
    values, identity, profile, path, host = setup
    wake.bind(values, identity, "thread-one", lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))
    host.failure = TurnStartUncertain("reply lost")
    wake.run_once(values, identity, live=True, host_factory=lambda: host)
    profile["ack_cursor"] = 1
    result = wake.run_once(values, identity, live=True, host_factory=lambda: host)
    state = wake._load(wake._state_path(values, profile["chat_id"]))
    assert state["wake_intent"]["state"] == "uncertain"
    assert result["status"] == "uncertain"
    assert len(host.prompts) == 1


def test_late_observer_cannot_overwrite_replacement_execution(setup, monkeypatch):
    monkeypatch.setattr(wake, "MIN_WAKE_INTERVAL_SECONDS", 0)
    values, identity, profile, path, host = setup
    callbacks = []
    monkeypatch.setattr(host, "set_turn_observer", callbacks.append, raising=False)
    wake.bind(values, identity, "thread-one", lambda: host)
    wake.set_enabled(values, identity, True)
    for i in (1, 2):
        put(path, profile, message(i))
        wake.run_once(values, identity, live=True, host_factory=lambda: host)
    assert len(callbacks) == 2
    binding = wake._state_path(values, profile["chat_id"])
    before = binding.read_bytes()
    callbacks[0]("thread-one", "turn-one", "interrupted")
    assert binding.read_bytes() == before


@pytest.mark.parametrize("facts", [
    {"backendId": "remote", "writerBackendId": "other", "registered": True},
    {"environment": {"selected": True, "ready": False, "connected": True}},
    {"environment": {"selected": True, "ready": True, "connected": False}},
    {"pendingInteractions": ["question"]}, {"unsentDraft": "private"},
    {"observerOnly": True}, {"cleanupPending": True},
])
def test_idle_label_cannot_override_owner_conflicts(setup, monkeypatch, facts):
    values, identity, profile, path, host = setup
    wake.bind(values, identity, "thread-one", lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))
    read = host.read_thread
    monkeypatch.setattr(host, "read_thread", lambda thread: {**read(thread), **facts})
    result = wake.run_once(values, identity, live=True, host_factory=lambda: host)
    assert result["status"] == "notification_only"
    assert not host.prompts and ("resume", "thread-one") not in host.calls
    assert profile.get("ack_cursor", 0) == 0


def test_write_error_after_commit_retains_reservation_and_unread_mail(setup, monkeypatch):
    values, identity, profile, path, host = setup
    wake.bind(values, identity, "thread-one", lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))
    save = wake._save
    def committed(binding_path, state):
        save(binding_path, state)
        if (state.get("last_attempt") or {}).get("state") == "accepted":
            raise OSError("lost persistence confirmation")
    monkeypatch.setattr(wake, "_save", committed)
    with pytest.raises(OSError, match="lost persistence"):
        wake.run_once(values, identity, live=True, host_factory=lambda: host)
    monkeypatch.setattr(wake, "_save", save)
    put(path, profile, message(2))
    result = wake.run_once(values, identity, live=True, host_factory=lambda: host)
    assert result["status"] == "uncertain" and len(host.prompts) == 1
    assert wake.eligible_events(path, profile) == ["MESSAGE:2", "MESSAGE:1"]
    assert profile.get("ack_cursor", 0) == 0


def test_changed_writer_cannot_retarget_bound_thread(setup, monkeypatch):
    values, identity, profile, path, host = setup
    read = host.read_thread
    owner = {"backendId": "a", "writerBackendId": "a", "ownerGeneration": 1}
    monkeypatch.setattr(host, "read_thread", lambda thread: {**read(thread), **owner})
    wake.bind(values, identity, "thread-one", lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))
    owner.update(backendId="b", writerBackendId="b")
    result = wake.run_once(values, identity, live=True, host_factory=lambda: host)
    assert result["reason"] == "owner_changed" and not host.prompts
    assert ("resume", "thread-one") not in host.calls


def test_empty_projection_reconciles_history_without_new_submission(setup):
    values, identity, profile, path, host = setup
    wake.bind(values, identity, "thread-one", lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))
    host.failure = TurnStartUncertain("lost")
    wake.run_once(values, identity, live=True, host_factory=lambda: host)
    profile["ack_cursor"] = 1
    host.found = ("turn-one", "completed")
    result = wake.run_once(values, identity, live=True, host_factory=lambda: host)
    state = wake._load(wake._state_path(values, profile["chat_id"]))
    assert result["status"] == "already_woken" and len(host.prompts) == 1
    assert state["wake_intent"]["state"] == "completed"


def test_wake_content_keeps_control_loop_outside_prompt(setup):
    values, identity, profile, path, host = setup
    wake.bind(values, identity, "thread-one", lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1, text="private-human-text"))
    wake.run_once(values, identity, live=True, host_factory=lambda: host)
    assert "poll --check" not in host.prompts[0]
    assert "MESSAGE:1" in host.prompts[0] and "private-human-text" not in host.prompts[0]
    assert "private-human-text" in path.with_name(path.name + ".poll.json").read_text()


def test_busy_execution_lease_retains_unread_input(setup, monkeypatch):
    values, identity, profile, path, host = setup
    wake.bind(values, identity, "thread-one", lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))
    def busy(_fd, flags):
        assert flags & wake.fcntl.LOCK_NB
        raise BlockingIOError
    monkeypatch.setattr(wake.fcntl, "flock", busy)
    with pytest.raises(wake.ClientError, match="operation in progress"):
        wake.run_once(values, identity, live=True, host_factory=lambda: host)
    assert not host.prompts and wake.eligible_events(path, profile) == ["MESSAGE:1"]


def test_unread_mail_after_aborted_start_is_preserved(setup):
    values, identity, profile, path, host = setup
    wake.bind(values, identity, "thread-one", lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))
    host.failure = CodexHostRejected("aborted")
    assert wake.run_once(values, identity, live=True, host_factory=lambda: host)["status"] == "turn_rejected"
    assert wake.eligible_events(path, profile) == ["MESSAGE:1"]
    assert profile.get("ack_cursor", 0) == 0


def test_terminal_observer_rejection_preserves_admitted_custody(setup, monkeypatch):
    values, identity, profile, path, host = setup
    wake.bind(values, identity, "thread-one", lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))
    def refused(*args, **kwargs):
        raise CodexHostRejected("observer detached")
    monkeypatch.setattr(host, "await_turn_terminal", refused)
    assert wake.run_once(values, identity, live=True, host_factory=lambda: host)["status"] == "turn_completion_unobserved"
    assert wake.run_once(values, identity, live=True, host_factory=lambda: host)["status"] == "uncertain"
    assert len(host.prompts) == 1 and profile.get("ack_cursor", 0) == 0


@pytest.mark.parametrize("key", ["writerGeneration", "storageProfileId", "hostId", "threadInstanceId",
                                 "settingsFingerprint", "composerRevision", "executionGeneration"])
def test_resume_cannot_hide_transient_destination_change(setup, monkeypatch, key):
    values, identity, profile, path, host = setup
    read = host.read_thread
    monkeypatch.setattr(host, "read_thread", lambda thread: {**read(thread), key: "original"})
    wake.bind(values, identity, "thread-one", lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))
    monkeypatch.setattr(host, "resume", lambda thread: {**read(thread), key: "replacement"})
    result = wake.run_once(values, identity, live=True, host_factory=lambda: host)
    assert result["status"] == "notification_only" and not host.prompts
    assert wake.eligible_events(path, profile) == ["MESSAGE:1"]


def test_intervening_composer_change_during_pickup_vetoes_dispatch(setup, monkeypatch):
    import threading

    from src import agentbus_lifecycle_client as lifecycle

    values, identity, profile, path, host = setup
    changed = threading.Event()
    read = host.read_thread
    monkeypatch.setattr(host, "read_thread", lambda thread: {**read(thread), "composerRevision": int(changed.is_set())})
    wake.bind(values, identity, "thread-one", lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))
    pickup = lifecycle.pickup_wake_refs

    def race(*args, **kwargs):
        pickup(*args, **kwargs)
        human = threading.Thread(target=changed.set)
        human.start()
        human.join(2)

    monkeypatch.setattr(lifecycle, "pickup_wake_refs", race)
    result = wake.run_once(values, identity, live=True, host_factory=lambda: host)
    assert changed.is_set() and result["status"] == "notification_only"
    assert not host.prompts and profile.get("ack_cursor", 0) == 0


@pytest.mark.parametrize("mode", ["legacy", "exact", "changed"])
def test_restart_checks_original_input_before_accepting_history(setup, monkeypatch, mode):
    from src.agentbus_codex_rpc_client import CodexAppServer

    values, identity, profile, path, host = setup
    wake.bind(values, identity, "thread-one", lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))
    host.failure = TurnStartUncertain("reply lost")
    assert wake.run_once(values, identity, live=True, host_factory=lambda: host)["status"] == "uncertain"
    binding = wake._state_path(values, profile["chat_id"])
    state = json.loads(binding.read_text())
    if mode == "legacy":
        del state["last_attempt"]["input_sha256"]
        binding.write_text(json.dumps(state))
    text = host.prompts[0] + (" extra" if mode == "changed" else "")
    rpc = CodexAppServer()
    calls = []

    def pages(method, params, **kwargs):
        calls.append(method)
        if method == "thread/turns/list":
            return {"data": [{"id": "one", "status": "completed"}]}
        assert method == "thread/items/list"
        return {"data": [{"turnId": "one", "item": {"type": "userMessage", "id": "native",
                          "content": [{"type": "text", "text": text}]}}]}

    monkeypatch.setattr(rpc, "request", pages)
    monkeypatch.setattr(host, "find_attempt", rpc.find_attempt)
    result = wake.run_once(values, identity, live=True, host_factory=lambda: host)
    assert result["status"] == ("already_woken" if mode == "exact" else "uncertain")
    assert len(host.prompts) == 1 and profile.get("ack_cursor", 0) == 0
    assert bool(calls) == (mode != "legacy")
    assert json.loads(binding.read_text())["last_attempt"]["attempt_id"] == state["last_attempt"]["attempt_id"]
