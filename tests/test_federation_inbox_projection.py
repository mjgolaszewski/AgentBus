"""Opt-in authenticated custody projection without local authority promotion."""
import asyncio
import json
import sqlite3
from functools import partial
from pathlib import Path

import pytest
from test_federation_bridge import pair as pair
from test_federation_bridge import payload

from src.agentbus_federation_bridge_service import FederationBridge
from src.agentbus_federation_inbox_service import InboxProjectionError, project_message
from src.agentbus_service import MessageStore, SendMessage


@pytest.mark.parametrize('queue_failure,late_upgrade', [(False, False), (True, False), (False, True)])
def test_real_recipient_ack_produces_signed_settlement_and_retirement(pair, monkeypatch, queue_failure, late_upgrade):
    from uuid import uuid4

    from test_federation_bridge import negotiate

    from src.agentbus_federation_inbox_service import bind_ordinary_delivery, enqueue_settlements
    from src.agentbus_federation_retirement_service import FederationRetirement
    from src.agentbus_message_lifecycle_service import LifecyclePolicy

    monkeypatch.setattr('src.agentbus_message_lifecycle_service.time.time', lambda: 100.0)
    bridges, stores, providers, _ = pair
    if not late_upgrade:
        negotiate(bridges, providers)
    sink = stores['remote']
    sink.channels.configure(('C123',))
    sink.lifecycle.activate_fresh(LifecyclePolicy(), instant=100)
    sink.participation.initialize_default_policy()
    route, secret = 'remote:agentbus:receiver', 'settlement-test-secret'.ljust(40, 'x')
    grant = sink.channels.issue_grant(channel='C123', repo='agentbus', route=route, actor='operator')
    _, session, revision = sink.channels.enroll(grant, repo='agentbus', route=route,
                                               display_name='receiver', session_secret=secret)
    sink.participation.acknowledge_policy(session, secret, revision)
    principal = sink.channels.principal(secret, route)
    attach(bridges, stores)
    bind_ordinary_delivery(bridges['remote'], sink, 'C123')
    bridges['home'].enqueue('settlement-test', 'remote', payload())
    asyncio.run(bridges['home'].submit_once())
    event = next(e for e in providers['home'].events if json.loads(e['text'])['kind'] == 'message')
    bridges['remote'].receive(event)
    cursor = sink.read('C123').messages[0].cursor
    assert sink._db.execute('SELECT count(*) FROM lifecycle_targets WHERE cursor=?', (cursor,)).fetchone()[0] == 1
    if late_upgrade:
        negotiate(bridges, providers)
    before = sink._db.total_changes
    enqueue_settlements(bridges['remote'], sink, 'C123')
    assert sink._db.total_changes == before  # Empty/unchanged work causes no periodic writes.
    # Destination delivery and mere reads produce no semantic settlement.
    asyncio.run(bridges['remote'].submit_once())
    assert all(json.loads(event['text'])['kind'] != 'settlement' for event in providers['remote'].events)
    if queue_failure:
        sink._db.execute("""CREATE TRIGGER deny_settlement BEFORE INSERT ON bridge_obligations
            WHEN NEW.kind='settlement' BEGIN SELECT RAISE(ABORT,'injected queue failure'); END""")
        sink._db.commit()
    posts = len(providers['remote'].events)
    result = sink.lifecycle.handle_batch(principal, [(cursor, str(uuid4()))], session_secret=secret)
    assert result['handled'] == 1 and len(providers['remote'].events) == posts
    if queue_failure:
        assert result['federation_settlement'] == 'pending_recovery'
        assert sink._db.execute('SELECT semantic_ack_at FROM lifecycle_targets WHERE cursor=?', (cursor,)).fetchone()[0] is not None
        sink._db.execute('DROP TRIGGER deny_settlement')
        sink._db.commit()
    else:
        assert sink._db.execute("SELECT count(*) FROM bridge_obligations WHERE kind='settlement'").fetchone()[0] == 1
    asyncio.run(bridges['remote'].submit_once())
    before = sink._db.total_changes
    enqueue_settlements(bridges['remote'], sink, 'C123')
    assert sink._db.total_changes == before
    for event in providers['remote'].events:
        bridges['home'].receive(event)
    row = stores['home'].federation.obligation('home', 'settlement-test', 'remote')
    assert row['state'] == 'acknowledged'
    assert sink.read('C123').messages[0].sender_assurance == 'legacy'
    monkeypatch.undo()
    # Advance only retention time; terminal state came through real ACK and signed ingress.
    stores['home']._db.execute("UPDATE bridge_obligations SET updated_at='2020-01-01T00:00:00+00:00' "
                              "WHERE origin_message_id='settlement-test'")
    stores['home']._db.commit()
    retirement = FederationRetirement(stores['home']._db)
    assert retirement.apply(retirement.preview(now=1_700_000_000))['archived'] == 1
    event = next(e for e in providers['remote'].events if json.loads(e['text'])['kind'] == 'settlement')
    bridges['home'].receive(event)
    assert stores['home'].federation.obligation('home', 'settlement-test', 'remote')['retired']
    # Origin receipt proves settlement reached origin; destination still cannot
    # retire on its own semantic ACK alone.
    assert not FederationRetirement(sink._db).preview(now=1_700_000_000)['inbound_eligible']
    asyncio.run(bridges['home'].submit_once())
    for original in providers['home'].events:
        if json.loads(original['text'])['kind'] == 'receipt':
            bridges['remote'].receive(original)
    sink._db.execute("UPDATE federated_messages SET received_at='2020-01-01T00:00:00+00:00'")
    sink._db.execute("UPDATE bridge_obligations SET updated_at='2020-01-01T00:00:00+00:00' WHERE kind='settlement'")
    sink._db.commit()
    retirement = FederationRetirement(sink._db)
    plan = retirement.preview(now=1_700_000_000)
    assert len(plan['inbound_eligible']) == 1
    assert retirement.apply(plan)['inbound_archived'] == 1
    original = next(e for e in providers['home'].events if json.loads(e['text'])['kind'] == 'message')
    bridges['remote'].receive(original)
    assert sink.federation.capacity()['rows']['federated_messages'] == 0
    assert sink.federation.capacity()['rows']['federation_inbox_projection'] == 0
    assert len(sink.read('C123').messages) == 1
    from src.agentbus_federation_retirement_service import ArchiveIntegrityError
    sink._db.execute("UPDATE federation_retired_inbound SET payload=x'00'")
    sink._db.commit()
    with pytest.raises(ArchiveIntegrityError):
        bridges['remote'].receive(original)
    providers['remote'].events = [original]
    reader = 'remote/remote-publisher'
    before = sink.federation.checkpoint(reader)
    with pytest.raises(ArchiveIntegrityError):
        asyncio.run(bridges['remote'].recover_once())
    assert sink.federation.checkpoint(reader) == before


def attach(bridges, stores):
    for name, bridge in bridges.items():
        bridge.project_message = partial(project_message, stores[name], 'C123')


def test_projection_deduplicates_provider_retry_and_service_restart(pair):
    bridges, stores, providers, _ = pair
    attach(bridges, stores)
    original = json.loads(payload())
    original.update(thread_ts='99.000001', reply_to_cursor=123)
    bridges['home'].enqueue('m1', 'remote', json.dumps(original))
    asyncio.run(bridges['home'].submit_once())
    event = providers['home'].events[0]
    bridges['remote'].receive(event)
    first = stores['remote'].read('C123').messages[0]
    assert first.text == 'nonce' and first.sender == 'home:agentbus:sender'
    assert first.sender_assurance == 'legacy' and first.slack_ts == event['ts']
    assert first.thread_ts is None and first.reply_to_cursor is None
    from src.agentbus_codex_wake_events_client import _candidate
    assert _candidate({'kind': 'MESSAGE', 'id': str(first.cursor), 'message': {
        **first.model_dump(), 'actionable': True, 'action_reason': 'addressed to this identity'}},
        'remote:agentbus:receiver') is None
    assert stores['remote'].participation.roster() == []
    stored = stores['remote']._db.execute('SELECT payload FROM federated_messages').fetchone()[0]
    assert json.loads(stored)['reply_to_cursor'] == 123
    bridges['remote'].receive(dict(event, ts='2.000001'))
    assert len(stores['remote'].read('C123').messages) == 1
    path = stores['remote']._db.execute('PRAGMA database_list').fetchone()['file']
    stores['remote'].close()
    reopened = MessageStore(Path(path))
    stores['remote'] = reopened
    bridge = FederationBridge(reopened.federation, bridges['remote'].identity,
        bridges['remote'].bindings, providers['remote'])
    bridge.project_message = partial(project_message, reopened, 'C123')
    bridge.receive(dict(event, ts='3.000001'))
    assert reopened.read('C123').messages[0].cursor == first.cursor
    assert len(reopened.read('C123').messages) == 1
    assert reopened._db.execute('SELECT COUNT(*) FROM federation_inbox_projection').fetchone()[0] == 1
    asyncio.run(bridge.submit_once())
    bridges['home'].receive(providers['remote'].events[0])
    assert stores['home'].read('C123').messages == []
    assert stores['home'].federation.obligation('home', 'm1', 'remote')['state'] == 'destination_accepted'


def test_projection_failure_rolls_back_inbox_and_withholds_receipt(pair):
    bridges, stores, providers, _ = pair
    attach(bridges, stores)
    bridges['home'].enqueue('m1', 'remote', payload())
    asyncio.run(bridges['home'].submit_once())
    db = stores['remote']._db
    db.execute('''CREATE TRIGGER reject_projection BEFORE INSERT ON federation_inbox_projection
        BEGIN SELECT RAISE(ABORT, 'injected projection failure'); END''')
    with pytest.raises(sqlite3.Error):
        bridges['remote'].receive(providers['home'].events[0])
    for table in ('messages', 'federation_inbox_projection', 'bridge_obligations'):
        assert db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0] == 0
    assert db.execute('SELECT COUNT(*) FROM federated_messages').fetchone()[0] == 1
    db.execute('DROP TRIGGER reject_projection')
    bridges['remote'].receive(providers['home'].events[0])
    assert len(stores['remote'].read('C123').messages) == 1
    assert db.execute('SELECT COUNT(*) FROM bridge_obligations').fetchone()[0] == 1


def test_projection_never_reuses_an_occupied_local_provider_timestamp(pair):
    bridges, stores, providers, _ = pair
    attach(bridges, stores)
    bridges['home'].enqueue('m1', 'remote', payload())
    asyncio.run(bridges['home'].submit_once())
    event = providers['home'].events[0]
    original = stores['remote'].append('C123', event['ts'],
        SendMessage(sender='local', recipient='reader', audience='direct', text='existing'))
    with pytest.raises(InboxProjectionError):
        bridges['remote'].receive(event)
    assert stores['remote'].read('C123').messages == [original]
    assert stores['remote']._db.execute('SELECT COUNT(*) FROM bridge_obligations').fetchone()[0] == 0


@pytest.mark.parametrize('stamp', [None, '', 'NaN', '-1.0', '0.000000', 'invented-reference'])
def test_projection_requires_actual_provider_timestamp(pair, stamp):
    bridges, stores, providers, _ = pair
    attach(bridges, stores)
    bridges['home'].enqueue('m1', 'remote', payload())
    asyncio.run(bridges['home'].submit_once())
    with pytest.raises(InboxProjectionError):
        bridges['remote'].receive(dict(providers['home'].events[0], ts=stamp))
    assert stores['remote'].read('C123').messages == []
    assert stores['remote']._db.execute('SELECT COUNT(*) FROM bridge_obligations').fetchone()[0] == 0


def test_projection_cannot_be_created_from_unadmitted_labels(pair):
    _, stores, _, _ = pair
    with pytest.raises(InboxProjectionError, match='authenticated custody'):
        project_message(stores['remote'], 'C123', 'home', 'invented', 'remote', payload(), '1.000001')
    assert stores['remote'].read('C123').messages == []


@pytest.mark.parametrize('raw_carrier', [False, True])
def test_projection_duplicate_race_across_independent_connections(pair, raw_carrier):
    from concurrent.futures import ThreadPoolExecutor

    bridges, stores, providers, _ = pair
    attach(bridges, stores)
    bridges['home'].enqueue('m1', 'remote', payload())
    asyncio.run(bridges['home'].submit_once())
    if raw_carrier:
        event = providers['home'].events[0]
        stores['remote'].append('C123', event['ts'], SendMessage(
            sender='slack:bot', text=event['text'], audience='unrouted'))
    path = Path(stores['remote']._db.execute('PRAGMA database_list').fetchone()['file'])
    second = MessageStore(path)
    other = FederationBridge(second.federation, bridges['remote'].identity,
        bridges['remote'].bindings, providers['remote'])
    other.project_message = partial(project_message, second, 'C123')
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda bridge: bridge.receive(providers['home'].events[0]),
                          [bridges['remote'], other]))
        for table in ('messages', 'federation_inbox_projection', 'bridge_obligations'):
            expected = 2 if raw_carrier and table == 'messages' else 1
            assert second._db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0] == expected
    finally:
        second.close()


def test_raw_signed_carrier_gets_distinct_notification_without_reassigning_timestamp(pair):
    bridges, stores, providers, _ = pair
    attach(bridges, stores)
    bridges['home'].enqueue('raw-recovery', 'remote', payload())
    asyncio.run(bridges['home'].submit_once())
    event = providers['home'].events[0]
    store = stores['remote']
    raw = store.append('C123', event['ts'], SendMessage(
        sender='slack:remote-bot', audience='unrouted', text=event['text']))
    raw_row = dict(store._db.execute('SELECT * FROM messages WHERE cursor=?', (raw.cursor,)).fetchone())
    bridges['remote'].receive(event)
    notifications = store.read('C123').messages
    assert len(notifications) == 2
    notification = notifications[1]
    assert notification.cursor != raw.cursor and notification.slack_ts == ''
    assert notification.text == 'nonce' and notification.sender_assurance == 'legacy'
    assert store.message_by_ts('C123', event['ts']) == raw
    assert dict(store._db.execute('SELECT * FROM messages WHERE cursor=?', (raw.cursor,)).fetchone()) == raw_row
    assert store._db.execute('SELECT COUNT(*) FROM local_delivery_observations').fetchone()[0] == 0
    bridges['remote'].receive(event)
    assert len(store.read('C123').messages) == 2
    assert store._db.execute('SELECT COUNT(*) FROM bridge_obligations').fetchone()[0] == 1
    path = Path(store._db.execute('PRAGMA database_list').fetchone()['file'])
    store.close()
    stores['remote'] = store = MessageStore(path)
    recovered = FederationBridge(store.federation, bridges['remote'].identity,
                                 bridges['remote'].bindings, providers['remote'])
    recovered.project_message = partial(project_message, store, 'C123')
    recovered.receive(event)
    assert store.read('C123').messages == notifications


@pytest.mark.parametrize('fault', ['different_text', 'direct', 'assured', 'foreign_channel'])
def test_collision_exception_is_only_for_exact_same_scope_raw_carrier(pair, fault):
    bridges, stores, providers, _ = pair
    attach(bridges, stores)
    bridges['home'].enqueue('raw-negative', 'remote', payload())
    asyncio.run(bridges['home'].submit_once())
    event = providers['home'].events[0]
    raw = SendMessage(sender='slack:bot', audience='unrouted', text=event['text'])
    if fault == 'different_text':
        raw.text += 'altered'
    elif fault == 'direct':
        raw.audience, raw.recipient = 'direct', 'remote:agentbus:receiver'
    elif fault == 'assured':
        raw._sender_assurance = 'slack-human'
    store = stores['remote']
    channel = 'C999' if fault == 'foreign_channel' else 'C123'
    original = store.append(channel, event['ts'], raw)
    if fault == 'foreign_channel':
        bridges['remote'].receive(event)
        assert len(store.read('C123').messages) == 1
        assert store.read(channel).messages == [original]
    else:
        with pytest.raises(InboxProjectionError):
            bridges['remote'].receive(event)
        assert store.read('C123').messages == [original]
        assert store._db.execute('SELECT COUNT(*) FROM bridge_obligations').fetchone()[0] == 0


def test_raw_recovery_failure_preserves_history_custody_and_checkpoint_until_retry(pair):
    bridges, stores, providers, _ = pair
    attach(bridges, stores)
    bridges['home'].enqueue('raw-rollback', 'remote', payload())
    asyncio.run(bridges['home'].submit_once())
    event = providers['home'].events[0]
    store, bridge = stores['remote'], bridges['remote']
    providers['remote'].events.append(event)
    original = store.append('C123', event['ts'], SendMessage(
        sender='slack:bot', text=event['text'], audience='unrouted'))
    store._db.execute('''CREATE TRIGGER fail_raw_projection BEFORE INSERT ON federation_inbox_projection
        BEGIN SELECT RAISE(ABORT, 'raw recovery failure'); END''')
    reader = bridge.identity.instance_id + '/' + bridge.identity.publisher_id
    before = store.federation.checkpoint(reader)
    with pytest.raises(sqlite3.Error):
        asyncio.run(bridge.recover_once())
    assert store.federation.checkpoint(reader) == before
    assert store.read('C123').messages == [original]
    assert store._db.execute('SELECT COUNT(*) FROM federated_messages').fetchone()[0] == 1
    assert store._db.execute('SELECT COUNT(*) FROM bridge_obligations').fetchone()[0] == 0
    store._db.execute('DROP TRIGGER fail_raw_projection')
    asyncio.run(bridge.recover_once())
    assert store.federation.checkpoint(reader) == event['ts']
    assert len(store.read('C123').messages) == 2


def test_forged_raw_carrier_cannot_create_notification_or_custody(pair):
    bridges, stores, providers, _ = pair
    attach(bridges, stores)
    bridges['home'].enqueue('raw-forgery', 'remote', payload())
    asyncio.run(bridges['home'].submit_once())
    event = dict(providers['home'].events[0])
    frame = json.loads(event['text'])
    frame['payload'] = frame['payload'].replace('nonce', 'forged')
    event['text'] = json.dumps(frame)
    store = stores['remote']
    original = store.append('C123', event['ts'], SendMessage(
        sender='slack:bot', text=event['text'], audience='unrouted'))
    with pytest.raises(ValueError):
        bridges['remote'].receive(event)
    assert store.read('C123').messages == [original]
    assert store._db.execute('SELECT COUNT(*) FROM federated_messages').fetchone()[0] == 0
