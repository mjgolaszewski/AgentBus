"""Operator Slack commands use verified users and immutable session authority."""

from __future__ import annotations

from dataclasses import replace

import pytest
from slack_sdk.socket_mode.request import SocketModeRequest

from src.agentbus_service import MessageStore, SlackReceiver
from src.agentbus_settings_service import Settings
from src.agentbus_slack_command_service import execute_command, resolve_session

POLICY = {
    "initial_interval_seconds": 60, "backoff_factor": 2,
    "max_interval_seconds": 1920, "control_check_max_seconds": 60,
    "jitter_fraction": 0, "overdue_grace_seconds": 120,
    "presentation_budget_bytes": None,
}


def ui_payload(kind, *, target='', page=0, channel='C123456', user='U123', button_channel=None):
    from src.agentbus_slack_ui_service import OperatorAction, action_button
    return {'type': 'block_actions', 'user': {'id': user}, 'channel': {'id': channel},
            'container': {'type': 'message', 'channel_id': channel, 'is_ephemeral': True},
            'actions': [action_button('Choose', OperatorAction(kind, button_channel or channel, target, page))]}


def test_enrollment_socket_sends_separate_copyable_command(enrolled):
    import uuid
    settings, store, _, web = enrolled
    request_id = str(uuid.uuid4())
    store.channels.request_enrollment(request_id=request_id, chat_id=str(uuid.uuid4()), repo='agentbus',
        route='agentbus:new-flower', display_name='New flower', session_secret='new-secret-with-at-least-32-characters')
    receiver = SlackReceiver(store, settings.slack_channel, 'BTEST', settings)
    socket = FakeSocket(web)
    try:
        receiver(socket, SocketModeRequest(type='slash_commands', envelope_id='enrollment-ui', payload={
            'command': '/agentbus', 'channel_id': settings.slack_channel, 'user_id': 'U123',
            'text': 'enrollments', 'trigger_id': 'enrollment-ui-trigger'}))
    finally:
        receiver._commands.shutdown(wait=True)
    assert len(web.ephemeral) == 2 and not web.posts
    assert web.ephemeral[1] == {'channel': settings.slack_channel, 'user': 'U123',
                               'text': f'/agentbus approve {request_id}', 'parse': 'none'}
    assert any(block['type'] == 'actions' for block in web.ephemeral[0]['blocks'])


def test_approval_button_duplicate_delivery_keeps_one_approval(enrolled):
    import uuid
    settings, store, _, web = enrolled
    request_id = str(uuid.uuid4())
    store.channels.request_enrollment(request_id=request_id, chat_id=str(uuid.uuid4()), repo='agentbus',
        route='agentbus:new-flower', display_name='New flower', session_secret='new-secret-with-at-least-32-characters')
    before = store._db.total_changes
    receiver = SlackReceiver(store, settings.slack_channel, 'BTEST', settings)
    socket = FakeSocket(web)
    request = SocketModeRequest(type='interactive', envelope_id='approval-button',
                               payload=ui_payload('approve', target=request_id))
    try:
        receiver(socket, request)
        receiver(socket, request)
    finally:
        receiver._commands.shutdown(wait=True)
    rows = store.channels.pending_enrollments(channel=settings.slack_channel)
    assert rows[0]['approved_channel'] == settings.slack_channel
    assert store._db.total_changes == before + 1
    assert len(socket.acks) == 2 and len(web.ephemeral) == 2 and not web.posts


@pytest.mark.parametrize('change', [{'user': 'U999'}, {'channel': 'CFOREIGN'}])
def test_button_authentication_precedes_lookup_and_custody(enrolled, change, monkeypatch):
    settings, store, _, web = enrolled
    calls = []
    monkeypatch.setattr(store.controls, 'recent_polls', lambda *_: calls.append('lookup'))
    receiver = SlackReceiver(store, settings.slack_channel, 'BTEST', settings)
    socket = FakeSocket(web)
    before = store._db.total_changes
    try:
        receiver(socket, SocketModeRequest(type='interactive', envelope_id='denied-button',
                                          payload=ui_payload('results', **change)))
    finally:
        receiver._commands.shutdown(wait=True)
    assert not calls and store._db.total_changes == before
    assert len(socket.acks) == 1 and not web.ephemeral and not web.posts


def test_button_cannot_change_rendered_channel(enrolled):
    settings, store, _, web = enrolled
    settings = replace(settings, slack_channels=('C123456', 'C654321'))
    store.channels.configure(settings.channels)
    receiver = SlackReceiver(store, settings.channels, 'BTEST', settings)
    socket = FakeSocket(web)
    before = store._db.total_changes
    try:
        receiver(socket, SocketModeRequest(type='interactive', envelope_id='foreign-button', payload=
            ui_payload('results', channel='C654321', button_channel='C123456')))
    finally:
        receiver._commands.shutdown(wait=True)
    assert store._db.total_changes == before
    assert len(web.ephemeral) == 1 and 'another channel' in web.ephemeral[0]['text']
    assert not web.posts


def test_results_discovery_button_does_not_mutate_or_publicly_post(enrolled):
    settings, store, sid, web = enrolled
    cid, _ = store.controls.issue_auxiliary(kind='poll', routes=None, session_ids=[sid],
                                          reason='Visible question?', actor='operator')
    store.controls.deliver(sid, SECRET)
    store.controls.acknowledge_control(cid, sid, SECRET, answer='Visible retained answer')
    before = store._db.total_changes
    receiver = SlackReceiver(store, settings.slack_channel, 'BTEST', settings)
    socket = FakeSocket(web)
    try:
        receiver(socket, SocketModeRequest(type='interactive', envelope_id='results-button',
                                          payload=ui_payload('results_page', target=cid)))
    finally:
        receiver._commands.shutdown(wait=True)
    assert len(web.ephemeral) == 1 and not web.posts
    assert store._db.total_changes == before
    assert 'Visible retained answer' in web.ephemeral[0]['text']
    assert 'agentbus:flower' in web.ephemeral[0]['text']
    assert 'Visible question?' in command(settings, store, web, 'results')


def test_button_rechecks_revoked_operator_before_worker_lookup(enrolled, monkeypatch):
    from src.agentbus_slack_ui_commands_service import execute_interaction, interaction_principal
    settings, store, _, web = enrolled
    payload = ui_payload('results')
    assert interaction_principal(payload, settings) == ('U123', settings.slack_channel)
    calls = []
    monkeypatch.setattr(store.controls, 'recent_polls', lambda *_: calls.append('lookup'))
    revoked = replace(settings, slack_operator_user_ids=frozenset())
    result = execute_interaction(payload, revoked, store, web)
    assert 'not enabled' in result and not calls and not web.ephemeral and not web.posts
SECRET = "session-secret-with-at-least-32-characters"


class FakeWeb:
    def __init__(self):
        self.posts = []
        self.ephemeral = []

    def chat_postMessage(self, **kwargs):
        self.posts.append(kwargs)
        return {"ok": True, "channel": kwargs["channel"], "ts": f"1700000000.{len(self.posts):06}"}

    def chat_postEphemeral(self, **kwargs):
        self.ephemeral.append(kwargs)
        return {"ok": True}


class FakeSocket:
    def __init__(self, web_client):
        self.web_client = web_client
        self.acks = []

    def send_socket_mode_response(self, response):
        self.acks.append(response)


@pytest.fixture
def enrolled(tmp_path):
    settings = Settings(api_token="x" * 32, slack_bot_token="xoxb-test",
                        slack_app_token="xapp-test", slack_channel="C123456",
                        db_path=tmp_path / "messages.sqlite3",
                        slack_operator_user_ids=frozenset({"U123"}))
    store = MessageStore(settings.db_path)
    store.channels.configure(settings.channels)
    store.participation.set_policy(scope="global", scope_key="*", values=POLICY, actor="operator")
    _, session_id, revision = store.participation.enroll(
        repo="agentbus", route="agentbus:flower", display_name="Flower", session_secret=SECRET)
    store.participation.acknowledge_policy(session_id, SECRET, revision)
    yield settings, store, session_id, FakeWeb()
    store.close()


def command(settings, store, web, text, *, user="U123", channel="C123456"):
    return execute_command({"command": "/agentbus", "channel_id": channel,
                            "user_id": user, "text": text}, settings, store, web)


@pytest.mark.parametrize('action', ['workers', 'doctor', 'pending', 'explain 1'])
def test_rc4_inspection_is_private_authorized_and_read_only(enrolled, action):
    settings, store, _, web = enrolled
    before = store._db.total_changes
    assert 'not enabled' in command(settings, store, web, action, user='U999')
    assert 'configured channel' in command(settings, store, web, action, channel='COTHER')
    result = command(settings, store, web, action)
    assert 'operator help' not in result
    assert store._db.total_changes == before and web.posts == []


def test_rc4_health_groups_sections_without_status_dot_noise(enrolled):
    settings, store, _, web = enrolled
    result = command(settings, store, web, 'health')
    for heading in ('Service', 'Workers', 'Channels', 'Queues', 'Storage', 'Federation', 'Qualification'):
        assert f'*{heading}*' in result
    assert '\n\n' in result
    assert not any(dot in result for dot in ('🟢', '🔵', '⚪', ' · '))
    assert 'not observed' in command(settings, store, web, 'workers')


def test_rc4_explain_uses_channel_local_cursor_and_never_exposes_receipt_secrets(enrolled):
    from src.agentbus_service import SendMessage
    settings, store, _, web = enrolled
    store.channels.configure(('C123456', 'COTHER'))
    store.lifecycle.activate_fresh()
    foreign = store.append('COTHER', '100.0', SendMessage(sender='slack:U123', text='FOREIGN CONTENT'))
    body = SendMessage(sender='slack:U123', recipient='agentbus:flower', audience='direct', text='PRIVATE BODY')
    body._sender_assurance = 'slack-human'
    own = store.append('C123456', '100.0', body)
    assert foreign.cursor != own.cursor
    before = store._db.total_changes
    result = command(settings, store, web, 'explain 1')
    assert 'Cursor `1`' in result and 'unclaimed' in result
    assert 'FOREIGN CONTENT' not in result and 'PRIVATE BODY' not in result
    assert 'pickup_token' not in result and SECRET not in result
    assert 'unavailable in this channel' in command(settings, store, web, 'explain 999999')
    assert 'positive channel-local cursor' in command(settings, store, web, 'explain -1')
    assert store._db.total_changes == before and web.posts == []
    pending = command(settings, store, web, 'pending flower')
    assert 'Cursor `1`' in pending and 'unclaimed' in pending
    assert 'FOREIGN CONTENT' not in pending and 'PRIVATE BODY' not in pending
    with store._db:
        store._db.execute('UPDATE lifecycle_targets SET deadline=0 WHERE cursor=?', (own.cursor,))
    before = store._db.total_changes
    assert 'unclaimed' in command(settings, store, web, 'pending')
    assert 'unclaimed' in command(settings, store, web, 'explain 1')
    assert store._db.total_changes == before


def test_rc4_inspection_argument_validation_and_block_bounds(enrolled):
    from src.agentbus_presentation_service import command_blocks
    settings, store, _, web = enrolled
    for action in ('workers extra','doctor extra','pending one two','explain 0','explain 9999999999999999999999'):
        assert command(settings, store, web, action).startswith('Use ')
    text = command(settings, store, web, 'health')
    blocks = command_blocks(text)
    assert len(blocks) <= 50
    assert all(len(block['text']['text']) <= 3000 for block in blocks[1:])
    assert sum(block['text']['text'].startswith('*') for block in blocks[1:]) >= 7
    assert not any(dot in command(settings, store, web, 'roster') for dot in ('🔵','🟢','⚪',' · '))


def test_rc4_doctor_reports_failed_worker_as_warning_without_repair(enrolled):
    from src.agentbus_status_api_service import service_dashboard
    from src.agentbus_worker_status_service import WorkerObservations
    settings, store, _, web = enrolled
    observations = WorkerObservations()
    observations.mark('task', 'failed', error='unexpected_task_failure')
    snapshot = service_dashboard(settings, store, workers=observations.snapshot())
    before = store._db.total_changes
    result = execute_command({'command':'/agentbus','channel_id':'C123456','user_id':'U123','text':'doctor'},
                             settings, store, web, dashboard=lambda: snapshot)
    assert 'Delivery task: WARN' in result and 'External poll / wake workers: UNKNOWN' in result
    assert store._db.total_changes == before and web.posts == []


def test_rc4_pending_bounds_rows_and_excludes_real_foreign_targets_and_controls(enrolled):
    from src.agentbus_service import SendMessage
    settings, store, session, web = enrolled
    store.channels.configure(('C123456','COTHER'))
    grant = store.channels.issue_grant(channel='COTHER', repo='agentbus', route='agentbus:foreign-only', actor='operator')
    _, foreign, revision = store.channels.enroll(grant, repo='agentbus', route='agentbus:foreign-only',
        display_name='Foreign', session_secret='foreign-session-secret-with-32-characters')
    store.participation.acknowledge_policy(foreign, 'foreign-session-secret-with-32-characters', revision)
    store.lifecycle.activate_fresh()
    for channel, route, total in (('COTHER','agentbus:foreign-only',1),('C123456','agentbus:flower',21)):
        for index in range(total):
            body = SendMessage(sender='slack:U123',recipient=route,audience='direct',text='not projected')
            body._sender_assurance = 'slack-human'
            store.append(channel,f'100.{index:06}',body)
    foreign_control, _ = store.controls.issue_auxiliary(kind='broadcast',routes=None,session_ids=[foreign],
                                                       reason='foreign question',actor='operator')
    own_control, _ = store.controls.issue_auxiliary(kind='broadcast',routes=None,session_ids=[session],
                                                   reason='local question',actor='operator')
    before = store._db.total_changes
    result = command(settings,store,web,'pending')
    assert 'bounded to 20 rows' in result and 'Cursor `21`' not in result
    assert 'foreign-only' not in result and foreign_control not in result
    assert own_control in result
    assert 'Unknown session or identity' in command(settings,store,web,'pending foreign-only')
    assert store._db.total_changes == before and web.posts == []


def test_rc4_unclassified_history_and_truncated_recovery_checks_remain_unknown(enrolled):
    from src.agentbus_operator_query_service import doctor_checks
    from src.agentbus_service import SendMessage
    from src.agentbus_status_api_service import service_dashboard
    settings, store, _, web = enrolled
    store.append('C123456','100.0',SendMessage(sender='slack:U123',text='unclassified legacy'))
    before = store._db.total_changes
    assert 'legacy unknown / pinned: `not classified`' in command(settings,store,web,'explain 1')
    snapshot = service_dashboard(settings,store)
    snapshot['channel_details_truncated'] = True
    checks = doctor_checks(snapshot)
    assert any(name == 'Recipient recovery' and state == 'UNKNOWN' for name,state,_ in checks)
    assert store._db.total_changes == before and web.posts == []


def test_mah_is_hidden_private_authorized_and_has_no_effects(enrolled):
    settings, store, _, web = enrolled
    before = store._db.total_changes
    assert 'not enabled' in command(settings, store, web, 'mah', user='U999')
    assert 'configured channel' in command(settings, store, web, 'mah', channel='COTHER')
    result = command(settings, store, web, 'mah')
    assert '*🌿 MAH!' in result and len(result.splitlines()) > 1
    assert '/agentbus mah' not in command(settings, store, web, 'help')
    assert store._db.total_changes == before
    assert web.posts == [] and web.ephemeral == []


def test_rich_help_roster_and_storage_maintenance_preserve_authority_and_custody(enrolled):
    settings, store, session_id, web = enrolled
    guide = command(settings, store, web, 'help')
    assert '*Inspect*' in guide and '*Lifecycle*' in guide and '*Storage*' in guide
    assert '`/agentbus storage checkpoint CONFIRM`' in guide
    roster = command(settings, store, web, 'roster')
    assert '*👥 Channel roster*' in roster and '`1` sessions' in roster
    assert '*agentbus:flower*' in roster and f'`{session_id[-6:]}`' in roster
    before = store._db.total_changes
    assert 'not enabled' in command(settings, store, web, 'storage', user='U999')
    assert 'Physical allocation' in command(settings, store, web, 'storage')
    assert 'No message, receipt, retry identity or credential rows were deleted' in command(settings, store, web, 'storage checkpoint CONFIRM')
    assert store._db.total_changes == before and web.posts == []


def test_lifecycle_health_discloses_policy_pins_and_shared_history(enrolled):
    settings, store, _, web = enrolled
    store.lifecycle.activate_fresh()
    result = command(settings, store, web, 'health')
    for label in ('unclaimed','picked up','handled','expired unclaimed','recovery required',
                  'Broadcast / poll receipts','Pinned shared history','Physical allocation','reusable database pages',
                  'pickup `86400s`','retention `2592000s`','retirement unqualified'):
        assert label in result
    assert 'local_custody_v2' in result


def test_unauthorized_slash_has_no_receipt_or_storage_effect(enrolled):
    settings, store, _, web = enrolled
    receiver = SlackReceiver(store, settings.channels, 'B123', settings)
    socket = FakeSocket(web)
    before = store._db.total_changes
    receiver(socket, SocketModeRequest(type='slash_commands', envelope_id='denied-before-custody', payload={
        'command':'/agentbus','channel_id':settings.slack_channel,'user_id':'U999',
        'trigger_id':'unauthorized-trigger','text':'health'}))
    receiver._commands.shutdown(wait=True)
    assert store._db.total_changes == before and web.posts == []
    assert 'not enabled' in socket.acks[0].payload['text']


def test_slash_send_checks_storage_before_any_provider_post(enrolled):
    settings, store, _, web = enrolled
    store.lifecycle.activate_fresh()
    with store._db:
        store._db.execute('CREATE TABLE storage_pressure (data BLOB)')
        store._db.execute('INSERT INTO storage_pressure VALUES (zeroblob(2097152))')
    store.lifecycle.policy = replace(store.lifecycle.policy, storage_bytes=1048576)
    assert 'storage capacity' in command(settings, store, web, 'send flower no premature post')
    assert web.posts == []


def test_pause_resume_are_idempotent_and_preserve_participation(enrolled):
    settings, store, session_id, web = enrolled
    short = session_id[-6:]
    assert "not enabled" in command(settings, store, web, f"pause {short}", user="U999")
    assert store.participation.presence(session_id)["work_paused"] is False
    assert "Work paused" in command(settings, store, web, f"pause {short}")
    assert "already paused" in command(settings, store, web, f"pause {short}")
    assert store.participation.presence(session_id)["work_paused"] is True
    assert store.controls.deliver(session_id, SECRET)[0]["kind"] == "pause_work"
    assert "work: paused" in command(settings, store, web, f"status {short}")
    assert "Work resumed" in command(settings, store, web, f"resume {short}")
    assert {item["kind"] for item in store.controls.deliver(session_id, SECRET)} == {
        "pause_work", "resume_work"}
    assert store.participation.presence(session_id)["state"] == "control_pending"
    assert store.participation.presence(session_id)["work_paused"] is False


def test_retire_requires_confirmation_and_stopped_session_cannot_resume(enrolled):
    settings, store, session_id, web = enrolled
    short = session_id[-6:]
    assert "irreversible" in command(settings, store, web, f"retire {short}")
    assert store.participation.presence(session_id)["state"] == "active_compliant"
    assert "Durable stop issued" in command(settings, store, web, f"retire {short} CONFIRM")
    controls = store.controls.deliver(session_id, SECRET)
    assert len(controls) == 1
    store.controls.acknowledge_stop(controls[0]["control_id"], session_id, SECRET)
    assert store.participation.presence(session_id)["state"] == "stopped"
    assert "Retired sessions" in command(settings, store, web, f"resume {short}")


def test_roster_metrics_send_and_checkpoint_use_same_short_resolver(enrolled):
    settings, store, session_id, web = enrolled
    short = session_id[-6:]
    assert short in command(settings, store, web, "roster")
    assert "Acknowledged inbox cursor" in command(settings, store, web, f"metrics {short}")
    assert "Delivered" in command(settings, store, web, f"wake {short} Please report progress")
    assert "Delivered" in command(settings, store, web, f"send {short} Another request")
    assert "Please report progress" in str(web.posts[0]["blocks"])
    assert store.inbox(settings.slack_channel, "agentbus:flower", 0, 20, None, False).messages[0].sender_assurance == "slack-human"
    assert "Checkpoint requested" in command(settings, store, web, f"checkpoint {short}")
    assert "received: 2" in command(settings, store, web, f"metrics {short}")


def test_suffix_collision_and_wrong_channel_fail_closed(enrolled):
    settings, store, session_id, web = enrolled
    assert "configured channel" in command(settings, store, web, "roster", channel="COTHER")
    assert "at least six" in command(settings, store, web, "pause 123")
    _, second, revision = store.participation.enroll(
        repo="agentbus", route="agentbus:other", display_name="Other", session_secret=SECRET+"-other")
    store.participation.acknowledge_policy(second, SECRET+"-other", revision)
    collision = second[:-6] + session_id[-6:]
    store._db.execute("UPDATE participation_sessions SET session_id = ? WHERE session_id = ?", (collision, second))
    store._db.commit()
    with pytest.raises(ValueError, match="ambiguous"):
        resolve_session(store, session_id[-6:])
    assert "ambiguous" in command(settings, store, web, f"pause {session_id[-6:]}")
    assert store.participation.presence(session_id)["work_paused"] is False


def test_empty_allowlist_disables_operator_commands(enrolled):
    settings, store, session_id, web = enrolled
    disabled = replace(settings, slack_operator_user_ids=frozenset())
    assert "not enabled" in command(disabled, store, web, f"pause {session_id[-6:]}")


def test_help_lists_every_command_and_is_private_to_authorized_users(enrolled):
    settings, store, _session_id, web = enrolled
    help_text = command(settings, store, web, "help")
    for name in ("roster", "status", "metrics", "send", "wake", "checkpoint", "pause", "resume", "retire"):
        assert name in help_text
    assert "CONFIRM" in help_text and "6–12" in help_text
    assert "not enabled" in command(settings, store, web, "help", user="U999")


def test_socket_ack_precedes_work_and_duplicate_invocation_is_not_reexecuted(enrolled):
    settings, store, session_id, web = enrolled
    receiver = SlackReceiver(store, settings.slack_channel, "B123", settings)
    socket = FakeSocket(web)
    request = SocketModeRequest(type="slash_commands", envelope_id="env-1", payload={
        "command": "/agentbus", "channel_id": settings.slack_channel,
        "user_id": "U123", "trigger_id": "same-invocation", "text": f"pause {session_id[-6:]}",
    })
    receiver(socket, request)
    receiver._commands.shutdown(wait=True)
    assert len(socket.acks) == 1 and "Checking" in socket.acks[0].payload["text"]
    assert len(web.ephemeral) == 1 and "Work paused" in web.ephemeral[0]["text"]
    receiver(socket, request)
    assert len(socket.acks) == 2 and "already received" in socket.acks[1].payload["text"]
    assert len(web.ephemeral) == 1


def test_pause_survives_service_restart(enrolled):
    settings, store, session_id, web = enrolled
    assert "Work paused" in command(settings, store, web, f"pause {session_id[-6:]}")
    store.close()
    reopened = MessageStore(settings.db_path)
    reopened.channels.configure(settings.channels)
    try:
        assert reopened.participation.self_presence(session_id, SECRET)["work_paused"] is True
        assert "Work resumed" in command(settings, reopened, web, f"resume {session_id[-6:]}")
    finally:
        reopened.close()


def test_identity_fragments_are_unique_current_channel_targets(enrolled):
    settings, store, session_id, web = enrolled
    for reference in ('flower', 'FLOWER', 'agentbus:flower'):
        assert resolve_session(store, reference, settings.slack_channel) == session_id
    assert 'Delivered' in command(settings, store, web, 'send flower Please report')
    assert 'Work paused' in command(settings, store, web, 'pause flow')
    assert 'Checkpoint requested' in command(settings, store, web, 'checkpoint FLOWER')
    assert 'Participation:' in command(settings, store, web, 'status agentbus:flower')


def test_ambiguous_identity_fragment_has_no_message_or_control_effect(enrolled):
    settings, store, session_id, web = enrolled
    secret = SECRET + '-bud'
    _, other, revision = store.participation.enroll(
        repo='agentbus', route='agentbus:flower-bud', display_name='Bud', session_secret=secret)
    store.participation.acknowledge_policy(other, secret, revision)
    for action in ('send flower inspect', 'wake flower inspect', 'pause flower', 'checkpoint flower', 'retire flower CONFIRM'):
        assert 'ambiguous' in command(settings, store, web, action)
    assert web.posts == []
    assert store.controls.deliver(session_id, SECRET) == []
    assert store.controls.deliver(other, secret) == []
    assert resolve_session(store, 'agentbus:flower', settings.slack_channel) == session_id


def test_identity_resolution_filters_foreign_sessions_before_presence(enrolled, monkeypatch):
    settings, store, session_id, web = enrolled
    store.channels.configure((settings.slack_channel, 'CFOREIGN'))
    secret = SECRET + '-foreign'
    grant = store.channels.issue_grant(
        channel='CFOREIGN', route='agentbus:flower-foreign', repo='agentbus', actor='operator')
    _, foreign, revision = store.channels.enroll(grant, repo='agentbus', route='agentbus:flower-foreign',
                                               display_name='Foreign', session_secret=secret)
    store.participation.acknowledge_policy(foreign, secret, revision)
    original = store.participation.presence

    def scoped_presence(candidate, **kwargs):
        assert candidate != foreign, 'foreign presence must not be queried during scoped resolution'
        return original(candidate, **kwargs)

    monkeypatch.setattr(store.participation, 'presence', scoped_presence)
    assert resolve_session(store, 'flower', settings.slack_channel) == session_id
    for reference in (foreign, foreign[-6:], 'foreign'):
        with pytest.raises(KeyError):
            resolve_session(store, reference, settings.slack_channel)
    assert web.posts == []


def test_old_alias_and_invalid_reference_cannot_select_a_session(enrolled):
    settings, store, session_id, web = enrolled
    store.participation.rename(session_id, SECRET, 'agentbus:blossom')
    assert resolve_session(store, 'blossom', settings.slack_channel) == session_id
    with pytest.raises(KeyError):
        resolve_session(store, 'flower', settings.slack_channel)
    for reference in ('%', '_', 'a' * 81, '<@U123>'):
        with pytest.raises(ValueError):
            resolve_session(store, reference, settings.slack_channel)


def receive_reply(settings, store, web, thread, text='human reply', *, user='U123', ts='1800000000.000001'):
    from src.agentbus_channel_ingress_service import append_scoped
    from src.agentbus_service import normalize_event
    _, message = normalize_event({'type':'message','channel':settings.slack_channel,
                                  'user':user,'ts':ts,'thread_ts':thread,'text':text},
                                 settings.slack_channel, 'BLOCAL')
    return append_scoped(store, settings.slack_channel, ts, message,
                         operator_user_ids=settings.slack_operator_user_ids)


def test_regular_reply_to_slash_send_has_identical_actionable_authority(enrolled):
    settings, store, session_id, web = enrolled
    assert 'Delivered' in command(settings, store, web, f'send {session_id} request root')
    root = store.read(settings.slack_channel).messages[-1]
    reply = receive_reply(settings, store, web, root.slack_ts)
    assert (reply.recipient, reply.kind, reply.audience, reply.sender_assurance) == (
        root.recipient, root.kind, root.audience, root.sender_assurance)
    assert reply.reply_to_cursor == root.cursor
    assert store.inbox(settings.slack_channel, 'agentbus:flower').messages[-1].actionable
    denied = receive_reply(settings, store, web, root.slack_ts, user='U999',ts='1800000000.000002')
    assert denied.audience == 'unrouted'
    assert denied.sender_assurance == 'slack-human'


def test_thread_reply_targets_one_proved_agent_and_preserves_ambiguity(enrolled):
    from src.agentbus_service import SendMessage
    settings, store, _, web = enrolled
    root = store.append(settings.slack_channel, '1700000000.010000',
                        SendMessage(sender='slack:U123', text='question', audience='unrouted'))
    answer = SendMessage(sender='agentbus:flower',text='answer',thread_ts=root.slack_ts)
    answer._sender_assurance='session'
    store.append(settings.slack_channel, '1700000000.010001', answer)
    assert receive_reply(settings, store, web, root.slack_ts).recipient == 'agentbus:flower'
    second_secret=SECRET+'-second'
    _, other, revision=store.participation.enroll(repo='agentbus',route='agentbus:other',display_name='Other',session_secret=second_secret)
    store.participation.acknowledge_policy(other,second_secret,revision)
    another=SendMessage(sender='agentbus:other',text='joined',thread_ts=root.slack_ts)
    another._sender_assurance='session'
    store.append(settings.slack_channel,'1700000000.010002',another)
    assert receive_reply(settings,store,web,root.slack_ts,ts='1800000000.000003').audience=='unrouted'


def test_regular_reply_reuses_send_quota_and_duplicate_does_not_spend_twice(enrolled,monkeypatch):
    settings,store,session_id,web=enrolled
    monkeypatch.setattr(store.send_rate,'MAX_SENDS',2)
    assert 'Delivered' in command(settings,store,web,f'send {session_id} root')
    root=store.read(settings.slack_channel).messages[-1]
    first=receive_reply(settings,store,web,root.slack_ts)
    assert first.audience=='direct'
    assert receive_reply(settings,store,web,root.slack_ts).cursor==first.cursor
    limited=receive_reply(settings,store,web,root.slack_ts,ts='1800000000.000004')
    assert limited.audience=='unrouted'
    assert 'rate exceeded' in command(settings,store,web,f'send {session_id} beyond quota')
    monkeypatch.setattr(store.send_rate,'MAX_SENDS',30)
    assert receive_reply(settings,store,web,root.slack_ts,ts='1800000000.000004').audience=='unrouted'


def test_retired_or_foreign_thread_target_stays_notification_only(enrolled):
    settings,store,session_id,web=enrolled
    assert 'Delivered' in command(settings,store,web,f'send {session_id} root')
    root=store.read(settings.slack_channel).messages[-1]
    assert 'Durable stop' in command(settings,store,web,f'retire {session_id} CONFIRM')
    controls=store.controls.deliver(session_id,SECRET)
    store.controls.acknowledge_stop(controls[0]['control_id'],session_id,SECRET)
    assert receive_reply(settings,store,web,root.slack_ts).audience=='unrouted'


def test_health_is_private_operator_only_and_does_not_need_a_target(enrolled):
    settings,store,_,web=enrolled
    assert 'not enabled' in command(settings,store,web,'health',user='U999')
    assert 'configured channel' in command(settings,store,web,'health',channel='CUNKNOWN')
    result=command(settings,store,web,'health')
    for word in ('AgentBus health','Version','Python','Channels','Federation','C123456'):
        assert word in result
    assert 'Slack `not observed`' in result  # A direct unit call cannot observe a socket.
    assert '*Channels*\n`1` enabled' in result
    assert '*Storage*\nDatabase including WAL sidecars: `' in result
    assert 'retention policy: not enabled' in result
    assert 'protocol `2`' in result
    assert settings.slack_bot_token not in result and str(settings.db_path) not in result
    assert web.posts==[]


def test_health_socket_response_uses_rich_blocks_without_public_post(enrolled):
    settings,store,_,web=enrolled
    receiver=SlackReceiver(store,settings.channels,'B123',settings)
    socket=FakeSocket(web)
    request=SocketModeRequest(type='slash_commands',envelope_id='health-1',payload={
        'command':'/agentbus','channel_id':settings.slack_channel,'user_id':'U123',
        'trigger_id':'health-trigger','text':'health'})
    receiver(socket,request)
    receiver._commands.shutdown(wait=True)
    assert len(web.ephemeral)==1 and not web.posts
    assert web.ephemeral[0]['channel']==settings.slack_channel
    assert web.ephemeral[0]['user']=='U123'
    assert web.ephemeral[0]['blocks'][0]['type']=='header'
    assert any(b.get('text',{}).get('type')=='mrkdwn' for b in web.ephemeral[0]['blocks'])


def test_rich_message_projection_escapes_mentions_preserves_machine_carrier(enrolled):
    import json
    settings,store,session_id,web=enrolled
    text='*bold* and `code` <@U999> <!channel> <https://example.com|look> & more'
    assert 'Delivered' in command(settings,store,web,f'send {session_id} {text}')
    posted=web.posts[-1]
    assert json.loads(posted['text'])['text']==text
    body=''.join(b['text']['text'] for b in posted['blocks'] if b['type']=='section')
    assert '*bold*' in body and '`code`' in body
    assert '<@' not in body and '<!' not in body
    assert '&lt;@U999&gt;' in body and '&amp;' in body
    assert all(b['text']['verbatim'] for b in posted['blocks'] if b['type']=='section')


def test_privileged_dashboard_lists_enabled_and_retained_channels_without_peer_health_claims(enrolled):
    from pathlib import Path
    from types import SimpleNamespace

    from src.agentbus_status_api_service import service_dashboard
    settings,store,_,_=enrolled
    store.channels.configure((settings.slack_channel,'CSECOND','CDISABLED'))
    store.channels.configure((settings.slack_channel,'CSECOND'))
    settings=replace(settings,slack_channel='',slack_channels=(settings.slack_channel,'CSECOND'),
                     federation_config=Path('/private/secret-config.json'))
    bridge=SimpleNamespace(channel='CSECOND',bindings={'peer-a':object()},private_key='never-display')
    before=store._db.total_changes
    result=service_dashboard(settings,store,bridge=bridge)
    assert {c['channel']:c['enabled'] for c in result['channels']}=={'C123456':True,'CSECOND':True,'CDISABLED':False}
    assert result['federation']['configured'] and result['federation']['initialized']
    assert result['federation']['origins']==['peer-a']
    assert result['federation']['remote_health']=='not_observed'
    assert store._db.total_changes==before
    assert 'secret-config' not in str(result) and 'never-display' not in str(result)


def test_rich_block_bounds_do_not_split_escaped_entities_or_change_locator():
    from html import unescape

    from src.agentbus_local_delivery_service import LOCATOR_PREFIX, _locator_key
    from src.agentbus_presentation_service import message_blocks, visible_text
    from src.agentbus_service import SendMessage
    message=SendMessage(sender='agentbus:flower',text=('&<>'*1900)+'\u202e')
    key='11111111-1111-4111-8111-111111111111'
    blocks=message_blocks(message,locator=LOCATOR_PREFIX+key)
    assert _locator_key(blocks)==key
    texts=[b['text']['text'] for b in blocks if b['type']=='section']
    assert all(len(text)<=3000 for text in texts)
    assert all(not text.endswith(('&','&a','&am','&amp','&l','&lt','&g','&gt')) for text in texts)
    assert ''.join(unescape(text) for text in texts)==visible_text(message.text)


def test_regular_reply_authorization_empty_allowlist_foreign_parent_and_atomic_failure(enrolled):
    import sqlite3

    from src.agentbus_service import SendMessage
    settings,store,session_id,web=enrolled
    assert 'Delivered' in command(settings,store,web,f'send {session_id} root')
    root=store.read(settings.slack_channel).messages[-1]
    disabled=replace(settings,slack_operator_user_ids=frozenset())
    assert receive_reply(disabled,store,web,root.slack_ts).audience=='unrouted'
    # A thread existing only in another channel cannot be resolved here.
    store.channels.configure((settings.slack_channel,'CSECOND'))
    other=SendMessage(sender='agentbus:flower',text='foreign-only')
    other._sender_assurance='session'
    store.append('CSECOND','1900000000.000001',other)
    assert receive_reply(settings,store,web,'1900000000.000001',ts='1800000000.000002').audience=='unrouted'
    used=store._db.execute('SELECT used FROM send_rate_buckets WHERE principal=?',('slack:U123',)).fetchone()[0]
    with store._db:
        store._db.execute("CREATE TRIGGER reject_human_reply BEFORE INSERT ON messages BEGIN SELECT RAISE(ABORT,'storage unavailable'); END")
    with pytest.raises(sqlite3.Error):
        receive_reply(settings,store,web,root.slack_ts,ts='1800000000.000003')
    assert store._db.execute('SELECT used FROM send_rate_buckets WHERE principal=?',('slack:U123',)).fetchone()[0]==used


def test_channel_broadcast_single_shared_control_no_message_fanout(enrolled):
    settings, store, sid, web = enrolled
    payload = {'command': '/agentbus', 'channel_id': 'C123456', 'user_id': 'U123',
               'text': 'broadcast Everyone read this', 'trigger_id': 'broadcast-trigger'}
    result = execute_command(payload, settings, store, web)
    assert '1 session' in result
    assert execute_command(payload, settings, store, web) == result
    assert not web.posts
    assert store._db.execute('SELECT count(*) FROM operator_controls').fetchone()[0] == 1
    assert store.controls.deliver(sid, SECRET)[0]['reason'] == 'Everyone read this'
    assert 'not enabled' in execute_command({**payload, 'user_id': 'U999'}, settings, store, web)
    assert 'configured channel' in execute_command({**payload, 'channel_id': 'CFOREIGN'}, settings, store, web)


def test_poll_snapshot_excludes_foreign_and_late_join_sessions(enrolled):
    settings, store, sid, web = enrolled
    settings = replace(settings, slack_channels=('C123456', 'C654321'))
    store.channels.configure(settings.channels)
    grant = store.channels.issue_grant(channel='C654321', route='agentbus:foreign', repo='agentbus', actor='operator')
    # Enrollment uses the same supported grant path as the live service.
    other = store.channels.enroll(grant, repo='agentbus', route='agentbus:foreign', display_name='Foreign',
        session_secret='foreign-secret-with-at-least-32-characters')
    payload = {'command': '/agentbus', 'channel_id': 'C123456', 'user_id': 'U123',
               'text': 'poll What is blocked?', 'trigger_id': 'poll-trigger'}
    result = execute_command(payload, settings, store, web)
    assert '1 session' in result
    late_secret = 'late-secret-with-at-least-32-characters'
    late_grant = store.channels.issue_grant(channel='C123456', route='agentbus:late', repo='agentbus', actor='operator')
    _, late, _ = store.channels.enroll(late_grant, repo='agentbus', route='agentbus:late',
                                      display_name='Late', session_secret=late_secret)
    assert execute_command(payload, settings, store, web) == result
    assert store.controls.deliver(late, late_secret) == []
    assert store.controls.deliver(other[1], 'foreign-secret-with-at-least-32-characters') == []
    assert store.controls.deliver(sid, SECRET)[0]['kind'] == 'poll'


def test_results_are_private_operator_and_channel_scoped(enrolled):
    settings, store, sid, web = enrolled
    cid, _ = store.controls.issue_auxiliary(kind='poll', routes=None, session_ids=[sid],
                                           reason='Ready?', actor='operator')
    store.controls.deliver(sid, SECRET)
    store.controls.acknowledge_control(cid, sid, SECRET, answer='waiting for CI')
    assert 'waiting for CI' in command(settings, store, web, f'results {cid}')
    assert 'not enabled' in command(settings, store, web, f'results {cid}', user='U999')
    settings = replace(settings, slack_channels=('C123456', 'C654321'))
    assert 'No announcement results' in command(settings, store, web, f'results {cid}', channel='C654321')


@pytest.mark.parametrize('name', ['', 'agentbus', '/AgentBus', '/a b', '/a/b', '/' + 'a' * 33])
def test_configured_command_rejects_invalid_names(enrolled, name):
    settings, _, _, _ = enrolled
    with pytest.raises(ValueError, match='AGENTBUS_SLACK_COMMAND'):
        replace(settings, slack_command=name)


def test_configured_command_help_and_authorization(enrolled):
    settings, store, _, web = enrolled
    settings = replace(settings, slack_command='/workspace-bus')
    payload = {'command': '/workspace-bus', 'channel_id': 'C123456', 'user_id': 'U123', 'text': 'help'}
    result = execute_command(payload, settings, store, web)
    assert '/workspace-bus approve' in result and '/agentbus' not in result
    before = store._db.total_changes
    assert 'not enabled' in execute_command(dict(payload, user_id='U999'), settings, store, web)
    assert 'configured channel' in execute_command(dict(payload, channel_id='COTHER'), settings, store, web)
    assert 'Unsupported' in execute_command(dict(payload, command='/agentbus'), settings, store, web)
    assert store._db.total_changes == before and web.posts == []


def test_unsupported_socket_command_has_no_custody_or_operator_effects(enrolled):
    settings, store, _, web = enrolled
    settings = replace(settings, slack_command='/workspace-bus')
    receiver = SlackReceiver(store, settings.slack_channel, 'BTEST', settings)
    socket = FakeSocket(web)
    before = store._db.total_changes
    try:
        receiver(socket, SocketModeRequest(type='slash_commands', envelope_id='unsupported-command', payload={
            'command': '/agentbus', 'channel_id': settings.slack_channel,
            'user_id': 'U123', 'text': 'retire anything CONFIRM', 'trigger_id': 'unsupported-trigger',
        }))
        assert len(socket.acks) == 1
        assert socket.acks[0].payload['response_type'] == 'ephemeral'
        assert 'Unsupported' in socket.acks[0].payload['text']
        assert store._db.total_changes == before and web.posts == [] and web.ephemeral == []
    finally:
        receiver._commands.shutdown(wait=True)


def test_configured_command_environment_uses_same_validation(monkeypatch):
    monkeypatch.setenv('AGENTBUS_API_TOKEN', 'x' * 32)
    monkeypatch.setenv('AGENTBUS_SLACK_BOT_TOKEN', 'xoxb-test')
    monkeypatch.setenv('AGENTBUS_SLACK_APP_TOKEN', 'xapp-test')
    monkeypatch.setenv('AGENTBUS_SLACK_CHANNEL', 'C123456')
    monkeypatch.delenv('AGENTBUS_SLACK_CHANNELS', raising=False)
    monkeypatch.setenv('AGENTBUS_SLACK_COMMAND', '/workspace-bus')
    assert Settings.from_env().slack_command == '/workspace-bus'
    monkeypatch.setenv('AGENTBUS_SLACK_COMMAND', '/invalid command')
    with pytest.raises(ValueError, match='AGENTBUS_SLACK_COMMAND'):
        Settings.from_env()


def test_configured_command_does_not_rewrite_human_poll_question(enrolled):
    settings, store, _, web = enrolled
    settings = replace(settings, slack_command='/workspace-bus')
    question = 'Does literal /agentbus remain unchanged?'
    result = execute_command({
        'command': settings.slack_command, 'channel_id': settings.slack_channel,
        'user_id': 'U123', 'text': 'poll ' + question, 'trigger_id': 'custom-command-poll',
    }, settings, store, web)
    assert result.startswith('Poll ')
    control_id = result.split()[1].removesuffix(':')
    with store._lock:
        retained = store._db.execute('SELECT reason FROM operator_controls WHERE control_id = ?',
                                     (control_id,)).fetchone()
    assert retained['reason'] == question


def test_health_location_uses_configured_prefix_and_reports_conflict(enrolled):
    from dataclasses import replace
    from types import SimpleNamespace

    from src.agentbus_operator_presentation_service import health_text
    from src.agentbus_status_api_service import service_dashboard
    settings, store, _session_id, web = enrolled
    settings = replace(settings, local_prefix='local-one')
    snapshot = service_dashboard(settings, store, bridge=SimpleNamespace(
        identity=SimpleNamespace(route_prefix='other'), channel=settings.channels[0], bindings={}))
    rendered = health_text(snapshot)
    assert rendered.index('Location') < rendered.index('*Service*')
    assert 'local-one' in rendered and 'conflict' in rendered.lower()
    assert 'observation' in rendered.lower() and 'actively monitoring' in rendered.lower()
    assert not web.posts


def test_private_confirmation_failure_retains_committed_control_and_safe_diagnostic(enrolled, monkeypatch, caplog):
    settings, store, _session, web = enrolled
    receiver = SlackReceiver(store, settings.channels, 'B123', settings)
    client = FakeSocket(web)
    def fail_reply(*_args):
        raise ModuleNotFoundError('private-path-and-secret-must-not-appear')
    monkeypatch.setattr(receiver, '_post_reply', fail_reply)
    receiver._finish_command(client, {'command':settings.slack_command,'channel_id':settings.channels[0],
        'user_id':'U123','text':'broadcast retained test','trigger_id':'diagnostic-trigger'})
    assert store._db.execute("SELECT count(*) FROM operator_controls WHERE kind='broadcast'").fetchone()[0]==1
    assert 'request accepted' in web.ephemeral[-1]['text']
    assert 'stage=private_publication' in caplog.text and 'exception=ModuleNotFoundError' in caplog.text
    assert 'private-path-and-secret' not in caplog.text
    receiver._commands.shutdown()


@pytest.mark.parametrize("aliases", [
    ("/agentbus",), ("/bus-alt", "/bus-alt"), ("",), ("/Upper",), ("/bad name",),
    tuple("/alias" + str(i) for i in range(9)), ["/bus-alt"],
])
def test_configured_aliases_are_explicit_bounded_and_unambiguous(enrolled, aliases):
    settings, _, _, _ = enrolled
    with pytest.raises(ValueError, match="AGENTBUS_SLACK_COMMAND_ALIASES"):
        replace(settings, slack_command_aliases=aliases)


def test_configured_alias_preserves_invocation_text_and_authority(enrolled):
    settings, store, _, web = enrolled
    settings = replace(settings, slack_command="/bus-main", slack_command_aliases=("/bus-alt",))
    payload = {"command": "/bus-alt", "channel_id": "C123456", "user_id": "U123", "text": "help"}
    original = dict(payload)
    assert "/bus-alt approve" in execute_command(payload, settings, store, web)
    assert payload == original
    before = store._db.total_changes
    assert "not enabled" in execute_command(dict(payload, user_id="U999"), settings, store, web)
    assert "configured channel" in execute_command(dict(payload, channel_id="COTHER"), settings, store, web)
    assert "Unsupported" in execute_command(dict(payload, command="/agentbus"), settings, store, web)
    assert store._db.total_changes == before and not web.posts
    question = "Literal /agentbus and /bus-alt remain unchanged?"
    result = execute_command(dict(payload, text="poll " + question, trigger_id="alias-poll"), settings, store, web)
    control = result.split()[1].removesuffix(":")
    assert store._db.execute("SELECT reason FROM operator_controls WHERE control_id=?", (control,)).fetchone()[0] == question


def test_socket_alias_keeps_original_command_and_private_health(enrolled, monkeypatch):
    from src import agentbus_slack_socket_service as socket_module

    settings, store, _, web = enrolled
    settings = replace(settings, slack_command="/bus-main", slack_command_aliases=("/bus-alt",))
    seen = []
    def invoke(payload, *args, **kwargs):
        seen.append(dict(payload))
        return execute_command(payload, *args, **kwargs)
    monkeypatch.setattr(socket_module, "execute_command", invoke)
    receiver = SlackReceiver(store, settings.channels, "BTEST", settings)
    socket = FakeSocket(web)
    payload = {"command": "/bus-alt", "channel_id": settings.channels[0], "user_id": "U123",
               "text": "health", "trigger_id": "alias-health"}
    try:
        receiver(socket, SocketModeRequest(type="slash_commands", envelope_id="alias-health", payload=payload))
    finally:
        receiver._commands.shutdown(wait=True)
    assert seen == [payload] and seen[0]["command"] == "/bus-alt"
    assert len(socket.acks) == 1 and len(web.ephemeral) == 1 and not web.posts
    assert "Command: `/bus-main`" in web.ephemeral[0]["text"]
    assert "Aliases: `/bus-alt`" in web.ephemeral[0]["text"]
    assert "Invoked: `/bus-alt`" in web.ephemeral[0]["text"]


def test_socket_alias_still_rejects_unknown_names_users_and_channels(enrolled):
    settings, store, _, web = enrolled
    settings = replace(settings, slack_command="/bus-main", slack_command_aliases=("/bus-alt",))
    receiver = SlackReceiver(store, settings.channels, "BTEST", settings)
    socket = FakeSocket(web)
    payload = {"command": "/bus-alt", "channel_id": settings.channels[0], "user_id": "U123",
               "text": "broadcast must not run", "trigger_id": "alias-denial"}
    before = store._db.total_changes
    try:
        for i, changes in enumerate(({"command": "/unconfigured"}, {"user_id": "U999"}, {"channel_id": "COTHER"})):
            receiver(socket, SocketModeRequest(type="slash_commands", envelope_id="alias-denial-" + str(i),
                                               payload={**payload, **changes}))
    finally:
        receiver._commands.shutdown(wait=True)
    assert len(socket.acks) == 3 and store._db.total_changes == before
    assert not web.ephemeral and not web.posts


def test_alias_enrollment_keeps_copyable_command_in_invoked_name(enrolled):
    import uuid

    settings, store, _, web = enrolled
    settings = replace(settings, slack_command="/bus-main", slack_command_aliases=("/bus-alt",))
    request_id = str(uuid.uuid4())
    store.channels.request_enrollment(request_id=request_id, chat_id=str(uuid.uuid4()), repo="agentbus",
        route="agentbus:alias-enrollment", display_name="Alias enrollment", session_secret="s" * 40)
    reply = execute_command({"command": "/bus-alt", "channel_id": settings.channels[0], "user_id": "U123",
                             "text": "enrollments"}, settings, store, web)
    assert reply.command_messages == ("/bus-alt approve " + request_id,)


def test_alias_environment_uses_primary_validation_and_explicit_list(monkeypatch):
    for name, value in {"API_TOKEN": "x" * 32, "SLACK_BOT_TOKEN": "xoxb-test", "SLACK_APP_TOKEN": "xapp-test",
                        "SLACK_CHANNEL": "C123456", "SLACK_COMMAND": "/bus-main",
                        "SLACK_COMMAND_ALIASES": " /bus-alt, /bus-two "}.items():
        monkeypatch.setenv("AGENTBUS_" + name, value)
    monkeypatch.delenv("AGENTBUS_SLACK_CHANNELS", raising=False)
    settings = Settings.from_env()
    assert settings.slack_commands == ("/bus-main", "/bus-alt", "/bus-two")
    assert settings.accepts_slack_command("/bus-alt") and not settings.accepts_slack_command("/agentbus")
    monkeypatch.setenv("AGENTBUS_SLACK_COMMAND_ALIASES", "/bus-alt,")
    with pytest.raises(ValueError, match="AGENTBUS_SLACK_COMMAND_ALIASES"):
        Settings.from_env()


@pytest.mark.parametrize('value',[True,0,65537,1.5,'2048'])
def test_federation_custody_setting_is_operator_bounded(enrolled,value):
    settings,_,_,_=enrolled
    with pytest.raises(ValueError,match='AGENTBUS_FEDERATION_CUSTODY_ROWS'):
        replace(settings,federation_custody_rows=value)


def test_ios_scope_dispatch_preserves_literal_text_and_existing_authorization(enrolled, monkeypatch):
    from src import agentbus_operator_scope_service as scope
    settings, store, _, web = enrolled
    captured = []

    def dispatch(parsed, *_args):
        captured.append(parsed)
        return "scoped request"

    monkeypatch.setattr(scope, "scoped_command", dispatch)
    text = "broadcast —federated — —location literal — punctuation"
    assert "not enabled" in command(settings, store, web, text, user="U999")
    assert "configured channel" in command(settings, store, web, text, channel="COTHER")
    assert not captured
    assert command(settings, store, web, text) == "scoped request"
    assert captured == [("broadcast", None, "—location literal — punctuation")]
    assert not web.posts


def test_cursor_header_uses_public_channel_position_and_preserves_locator_and_wire(tmp_path):
    from src.agentbus_local_delivery_service import LOCATOR_PREFIX, _locator_key
    from src.agentbus_presentation_service import posting_blocks
    from src.agentbus_service import SendMessage, encode_envelope
    store=MessageStore(tmp_path/'public-header.sqlite3')
    store.channels.configure(('C111','C222'))
    message=SendMessage(sender='local:demo:a',recipient='all',audience='broadcast',text='Exact wire text')
    before=encode_envelope(message)
    store.append('C222','100.1',message)
    local=store.append('C111','100.1',message)
    key='11111111-1111-4111-8111-111111111111'
    store._db.execute('INSERT INTO local_delivery_obligations(channel,request_id,request_hash,local_cursor,state) VALUES(?,?,?,?,?)',
                      ('C111',key,'a'*64,local.cursor,'pending'))
    store._db.commit()
    try:
        blocks=posting_blocks(message,store,'C111',key,'local')
        assert blocks[0]['elements'][0]['text'].startswith('`1` · local · 📤')
        assert _locator_key(blocks)==key and blocks[0]['block_id']==LOCATOR_PREFIX+key
        assert encode_envelope(message)==before
        unknown=posting_blocks(message,store,'C111',None,'local')
        assert unknown[0]['elements'][0]['text'].startswith('local · 📤')
        with pytest.raises(ValueError,match='same-channel'):
            posting_blocks(message,store,'C222',key,'local')
    finally:
        store.close()


def test_federation_capacity_warning_is_private_read_only_and_precedes_exhaustion(enrolled):
    from src.agentbus_operator_presentation_service import health_text
    from src.agentbus_operator_query_service import doctor_checks
    from src.agentbus_status_api_service import service_dashboard
    settings,store,_,_=enrolled
    before=store._db.total_changes
    snapshot=service_dashboard(settings,store)
    snapshot['federation']['custody_capacity']={'per_table_limit':10,'rows':{
        'bridge_obligations':8,'federated_messages':0,'federation_origin_messages':1,'federation_inbox_projection':0},'at_limit':[]}
    text=health_text(snapshot)
    assert 'bridge_obligations: `8/10`' in text and 'federation capacity at or above 80%' in text
    assert ('Federation custody capacity','WARN') in [(name,state) for name,state,_ in doctor_checks(snapshot)]
    snapshot['federation']['custody_capacity']['rows']['bridge_obligations']=7
    assert ('Federation custody capacity','OK') in [(name,state) for name,state,_ in doctor_checks(snapshot)]
    assert store._db.total_changes==before


def test_doctor_receipt_button_reuses_destination_authorization_and_has_no_post(enrolled):
    from src.agentbus_slack_ui_service import parse_action
    settings,store,_,web=enrolled
    before=store._db.total_changes
    from src.agentbus_status_api_service import service_dashboard
    snapshot=service_dashboard(settings,store)
    store.publications=object()  # Only adapter presence is observed; no destination methods are invoked.
    snapshot['optional_adapters']={'client_publication':True,'publication_states':{'uncertain':1},
        'local_a2a':False,'private_notice_states':{},'requested_stale_monitors':0}
    result=execute_command({'command':'/agentbus','channel_id':settings.slack_channel,'user_id':'U123','text':'doctor'},
                           settings,store,web,dashboard=lambda:snapshot)
    action=parse_action(next(block['elements'][0] for block in result.blocks if block['type']=='actions'))
    assert action.kind=='publication_page' and action.channel==settings.slack_channel and not action.target
    assert 'Publication receipts: WARN' in result and 'original receipt' in result
    assert not web.posts and store._db.total_changes==before


def test_poll_listing_never_looks_up_federated_health_history(enrolled):
    settings, store, _, web = enrolled
    class ForbiddenHistory:
        @property
        def store(self):
            raise AssertionError('poll listing looked up federation')
    store.operator_federation = ForbiddenHistory()
    result = command(settings, store, web, 'results')
    assert 'Federated' not in result.text
    assert 'Recent federated operations' not in str(result.blocks)


def test_explicit_federation_results_preserve_disabled_and_authorization(enrolled):
    settings, store, _, web = enrolled
    assert 'not configured' in command(settings, store, web, 'results federated')
    assert 'not enabled' in command(settings, store, web, 'results federated', user='U999')


def test_private_poll_reports_replace_expire_and_ignore_invalid_counts(monkeypatch):
    from src import agentbus_worker_status_service as status
    from src.agentbus_operator_presentation_service import workers_text
    now = [10]
    monkeypatch.setattr(status.time, "monotonic", lambda: now[0])
    observations = status.WorkerObservations()
    for bad in ("bad", "-1,0,0,0,0,0", "2,4,0,0,0,0", "3," * 60):
        observations.report_poll("one", bad)
    assert observations.poll_summary() is None
    for _ in range(2):
        observations.report_poll("one", "3,2,1,0,1,30")
    observations.report_poll("two", "4,2,0,1,2,60")
    snapshot = observations.poll_summary()
    assert snapshot == dict(sessions=2, checks=7, empty=4, suppressed=1, duplicates=1, messages=3, bytes=90)
    text = workers_text({"polling": snapshot})
    assert "output bytes `90`" in text and "Model tokens unknown" in text
    assert "CLI message writes `3`" in text and "Messages shown" not in text
    assert "does not confirm owner wake, consumption or ACK" in text
    now[0] += 181
    assert observations.poll_summary() is None
