"""Characterize released adapter boundaries; these are not AHP provider proofs."""

import json

import pytest
from test_codex_wake_client import message, put
from test_codex_wake_client import setup as setup

from src import agentbus_codex_wake_client as wake
from src.agentbus_codex_rpc_client import CodexHostRejected, TurnCompletionUncertain, TurnStartUncertain


def test_idle_observation_does_not_supply_atomic_admission(setup, monkeypatch):
    """A racing owner can accept input: the adapter has no idle epoch argument."""
    values, identity, profile, path, host = setup
    wake.bind(values, identity, "thread-one", lambda: host)
    wake.set_enabled(values, identity, True)
    put(path, profile, message(1))
    original_resume = host.resume

    def intervening_user_turn(thread_id):
        original_resume(thread_id)
        host.state = "active"

    monkeypatch.setattr(host, "resume", intervening_user_turn)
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
