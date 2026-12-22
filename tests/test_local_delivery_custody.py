"""Versioned local acceptance stays distinct from Slack submission and handling."""
import asyncio
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from test_service import AUTH, BOT_ID, CHANNEL, FakeSocket, enroll_for_thread

from src.agentbus_delivery_runtime_service import LocalDeliveryWorker
from src.agentbus_federation_bridge_service import ProviderCarrierRejected
from src.agentbus_local_delivery_service import LOCATOR_PREFIX, LocalDeliveryRejected, fingerprint
from src.agentbus_send_policy_service import validate_new_send
from src.agentbus_service import MessageStore, SendMessage, Settings, SlackPoster, create_app, encode_envelope


def test_local_acceptance_survives_slack_outage_and_deduplicates_request(tmp_path):
    settings = Settings(api_token='local-test-secret', slack_bot_token='xoxb-test',
                        slack_app_token='xapp-test', slack_channel=CHANNEL,
                        db_path=tmp_path / 'messages.sqlite3')
    calls = []

    def respond(request):
        if request.url.path == '/api/auth.test':
            return httpx.Response(200, json={'ok': True, 'bot_id': BOT_ID})
        calls.append(request)
        raise httpx.ConnectError('offline', request=request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    app = create_app(settings, http_client=http, socket_factory=FakeSocket)
    try:
        with TestClient(app) as client:
            secret = 'qualification-local-session-secret'
            session = enroll_for_thread(app.state.store, 'agentbus:flower', secret)
            enroll_for_thread(app.state.store, 'agentbus:other', 'other-qualification-session-secret')
            headers = {**AUTH, 'X-AgentBus-Session-Token': secret,
                       'X-AgentBus-Delivery-Version': '1', 'Idempotency-Key': str(uuid4()), 'X-AgentBus-Inbox-ID': app.state.store.channels.inbox_id(CHANNEL)}
            body = {'sender': 'agentbus:flower', 'recipient': 'agentbus:other', 'text': 'durable'}
            first = client.post('/v1/messages', headers=headers, json=body)
            assert first.status_code == 202
            assert first.json()['slack_ts'] == ''  # no fabricated provider timestamp
            assert first.headers['X-AgentBus-Delivery-Version'] == '1'
            assert first.headers['Location'] == f"/v1/requests/{headers['Idempotency-Key']}/outcome"
            again = client.post('/v1/messages', headers=headers, json=body)
            assert again.status_code == 202
            assert again.json()['cursor'] == first.json()['cursor']
            assert len(app.state.store.read(CHANNEL).messages) == 1
            conflict = client.post('/v1/messages', headers=headers, json={**body, 'text': 'changed'})
            assert conflict.status_code == 409
            assert len(app.state.store.read(CHANNEL).messages) == 1
            denied = client.post('/v1/messages', headers={**headers, 'X-AgentBus-Session-Token': 'wrong', 'X-AgentBus-Inbox-ID': app.state.store.channels.inbox_id(CHANNEL)},
                                 json=body)
            assert denied.status_code == 403
            stop_id, _ = app.state.store.controls.issue_stop(
                routes=['agentbus:flower'], reason='stop qualification', actor='operator')
            app.state.store.controls.deliver(session, secret)
            app.state.store.controls.acknowledge_stop(stop_id, session, secret)
            assert client.post('/v1/messages', headers=headers, json=body).status_code == 423
            assert len(app.state.store.read(CHANNEL).messages) == 1
    finally:
        asyncio.run(http.aclose())


def test_lifecycle_http_cutover_epoch_retry_and_old_client_fence(tmp_path, monkeypatch):
    from src.agentbus_message_lifecycle_service import LifecyclePolicy
    clock = [100.0]
    monkeypatch.setattr('src.agentbus_message_lifecycle_service.time.time', lambda: clock[0])
    settings = Settings(api_token='local-test-secret', slack_bot_token='xoxb-test',
        slack_app_token='xapp-test', slack_channel=CHANNEL, db_path=tmp_path / 'lifecycle.sqlite3',
        local_delivery_version=1)
    def respond(request):
        if request.url.path == '/api/auth.test':
            return httpx.Response(200, json={'ok':True, 'bot_id':BOT_ID})
        raise httpx.ConnectError('offline', request=request)
    http = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    app = create_app(settings, http_client=http, socket_factory=FakeSocket)
    try:
        with TestClient(app) as client:
            store = app.state.store
            secret = 'lifecycle-http-session-secret-at-least-32'
            enroll_for_thread(store, 'agentbus:flower', secret)
            enroll_for_thread(store, 'agentbus:other', 'lifecycle-other-session-secret-at-least-32')
            store.lifecycle.activate_fresh(LifecyclePolicy(epoch_seconds=10))
            headers = {**AUTH, 'X-AgentBus-Session-Token':secret,
                'X-AgentBus-Inbox-ID':store.channels.inbox_id(CHANNEL)}
            info = client.get('/v1/info', headers=headers)
            assert info.status_code == 200 and info.headers['X-AgentBus-Delivery-Version'] == '2'
            epoch = info.json()['lifecycle']['request_epoch']
            body = {'sender':'agentbus:flower', 'recipient':'agentbus:other', 'text':'original'}
            assert client.get('/v1/messages', headers=headers).status_code == 426
            capable = {**headers, 'X-AgentBus-Lifecycle-Version':'1'}
            assert client.post('/v1/messages', headers=capable, json=body).status_code == 426
            key = str(uuid4())
            versioned = {**capable, 'X-AgentBus-Delivery-Version':'2',
                'Idempotency-Key':key, 'X-AgentBus-Request-Epoch':epoch}
            first = client.post('/v1/messages', headers=versioned, json=body)
            assert first.status_code == 202, first.text
            cursor = first.json()['cursor']
            recipient_secret = 'lifecycle-other-session-secret-at-least-32'
            recipient = store.channels.principal(recipient_secret, 'agentbus:other')
            recipient_headers = {**capable, 'X-AgentBus-Session-Token':recipient_secret}
            receipt = {'session_id':recipient.session_id, 'receipt_id':str(uuid4())}
            assert client.post(f'/v1/messages/{cursor}/pickup', headers=capable, json=receipt).status_code == 403
            picked = client.post(f'/v1/messages/{cursor}/pickup', headers=recipient_headers, json=receipt)
            assert picked.status_code == 200 and picked.json()['state'] == 'picked_up'
            outcome = client.get(f'/v1/messages/{cursor}/outcome', headers=capable)
            assert outcome.json()['recipients'] == {'picked_up':1}
            assert receipt['receipt_id'] not in outcome.text and recipient.session_id not in outcome.text
            batch = client.post('/v1/receipts/handled', headers=recipient_headers, json={
                'session_id':recipient.session_id, 'receipts':[{'cursor':cursor, 'receipt_id':receipt['receipt_id']}]})
            assert batch.status_code == 200, batch.text
            assert batch.json()['handled'] == 1 and batch.json()['expired_unclaimed'] == 0
            stop, _ = store.controls.issue_stop(routes=['agentbus:other'], reason='test receipt recovery', actor='operator')
            store.controls.deliver(recipient.session_id, recipient_secret)
            store.controls.acknowledge_stop(stop, recipient.session_id, recipient_secret)
            assert client.post(f'/v1/messages/{cursor}/pickup', headers=recipient_headers, json=receipt).status_code == 423
            completed = client.post(f'/v1/messages/{cursor}/complete', headers=recipient_headers, json=receipt)
            assert completed.status_code == 200 and completed.json()['state'] == 'handled'
            assert client.post(f'/v1/messages/{cursor}/complete', headers=recipient_headers, json=receipt).json() == completed.json()
            clock[0] = 111
            retry = client.post('/v1/messages', headers=versioned, json=body)
            assert retry.status_code == 202 and retry.json()['cursor'] == first.json()['cursor']
            assert client.post('/v1/messages', headers={**versioned, 'Idempotency-Key':str(uuid4())}, json=body).status_code == 410
            assert client.post('/v1/messages', headers=versioned, json={**body, 'text':'changed'}).status_code == 409
            legacy = {**capable, 'X-AgentBus-Delivery-Version':'1', 'Idempotency-Key':str(uuid4())}
            assert client.post('/v1/messages', headers=legacy, json=body).status_code == 426
            assert store._db.execute('SELECT count(*) FROM local_delivery_obligations').fetchone()[0] == 1
        clock[0] = 100  # Clock rollback across an actual service close/reopen cannot reopen a rejected epoch.
        restarted = create_app(settings, http_client=http, socket_factory=FakeSocket)
        with TestClient(restarted) as client:
            assert client.post('/v1/messages', headers=versioned, json=body).status_code == 202
            rejected = client.post('/v1/messages', headers={**versioned, 'Idempotency-Key':str(uuid4())}, json=body)
            assert rejected.status_code == 410
            assert restarted.state.store._db.execute('SELECT count(*) FROM local_delivery_obligations').fetchone()[0] == 1
    finally:
        asyncio.run(http.aclose())


def accepted(store, key=None):
    message = SendMessage(sender='agentbus:flower', recipient='agentbus:other', text='local')
    message._sender_assurance = 'session'
    key = key or str(uuid4())
    return key, message, store.local_delivery.accept(CHANNEL, key, fingerprint(message.model_dump()),
                                                    message, 'test-principal')


def test_failed_outbox_insert_rolls_back_local_message_and_rate_reservation(tmp_path):
    import sqlite3

    store = MessageStore(tmp_path / 'state.sqlite3')
    try:
        with store._db:
            store._db.execute('''CREATE TRIGGER reject_local_obligation BEFORE INSERT
                ON local_delivery_obligations BEGIN SELECT RAISE(ABORT,'disk failure'); END''')
        with pytest.raises(sqlite3.Error):
            accepted(store)
        assert not store.read(CHANNEL).messages
        assert store._db.execute('SELECT count(*) FROM send_rate_buckets').fetchone()[0] == 0
    finally:
        store.close()


def test_exact_echo_keeps_one_cursor_across_response_race_duplicates_and_restart(tmp_path):
    path = tmp_path / 'state.sqlite3'
    store = MessageStore(path)
    key, message, original = accepted(store)
    blocks = [{'type': 'context', 'block_id': LOCATOR_PREFIX + key}]
    try:
        assert store.local_delivery.reserve(CHANNEL, key, now=1)
        assert store.local_delivery.accept_echo(CHANNEL, '100.000001', message, blocks)
        store.local_delivery.uncertain(CHANNEL, key)  # a lost response cannot regress the echo
        store.local_delivery.complete(CHANNEL, key, '100.000001')
        assert store.local_delivery.accept_echo(CHANNEL, '101.000001', message, blocks)
        assert len(store.read(CHANNEL).messages) == 1
        assert store.message_by_ts(CHANNEL, '101.000001').cursor == original.cursor
        assert not store.local_delivery.pending(now=1000)
    finally:
        store.close()

    store = MessageStore(path)
    try:
        assert store.local_delivery.accept_echo(CHANNEL, '102.000001', message, blocks)
        assert store.read(CHANNEL).messages[0].cursor == original.cursor
        assert store.read(CHANNEL).messages[0].slack_ts == '100.000001'
        forged = message.model_copy(update={'text': 'changed'})
        with pytest.raises(ValueError):
            store.local_delivery.accept_echo(CHANNEL, '103.000001', forged, blocks)
        assert len(store.read(CHANNEL).messages) == 1
    finally:
        store.close()


def test_pending_local_reply_is_readable_and_waits_for_real_parent_timestamp(tmp_path):
    store = MessageStore(tmp_path / 'state.sqlite3')
    try:
        enroll_for_thread(store, 'agentbus:flower', 'qualification-root-session-secret-32')
        root_key, _, root = accepted(store)
        enroll_for_thread(store, 'agentbus:other', 'qualification-reply-session-secret-32')
        reply = SendMessage(sender='agentbus:other', text='answer', kind='reply', reply_to_cursor=root.cursor)
        principal = validate_new_send(store, CHANNEL, reply, 'qualification-reply-session-secret-32')
        key = str(uuid4())
        child = store.local_delivery.accept(CHANNEL, key, fingerprint({'reply': root.cursor}), reply, principal)
        assert child.slack_ts == '' and child.thread_ts is None
        assert len(store.read(CHANNEL).messages) == 2

        class Poster:
            def __init__(self):
                self.calls = []

            async def post(self, message, *, message_id):
                self.calls.append((message_id, message.thread_ts))
                return f'200.{len(self.calls):06d}'

        poster = Poster()
        asyncio.run(LocalDeliveryWorker(store, poster, CHANNEL).submit_once())
        assert poster.calls == [(root_key, None), (key, '200.000001')]
        assert store.message(CHANNEL, child.cursor).reply_to_cursor == root.cursor
    finally:
        store.close()


def test_versioned_ordinary_carrier_requires_exact_echo_and_locator(tmp_path):
    settings = Settings(api_token='local-test-secret', slack_bot_token='xoxb-test',
                        slack_app_token='xapp-test', slack_channel=CHANNEL,
                        db_path=tmp_path / 'state.sqlite3')
    message = SendMessage(sender='agentbus:flower', recipient='agentbus:other', text='local')
    key = str(uuid4())
    response = {'ok': True, 'channel': CHANNEL, 'ts': '200.000001'}

    async def probe():
        async with httpx.AsyncClient(transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json=response))) as http:
            poster = SlackPoster(settings, http)
            with pytest.raises(ProviderCarrierRejected):
                await poster.post(message, message_id=key)
            response['message'] = {'text': encode_envelope(message), 'blocks': [
                {'type': 'context', 'block_id': LOCATOR_PREFIX + key}]}
            assert await poster.post(message, message_id=key) == '200.000001'
            response['message']['text'] = 'rewritten'
            with pytest.raises(ProviderCarrierRejected):
                await poster.post(message, message_id=key)

    asyncio.run(probe())


def test_blocked_carrier_survives_restart_but_verified_echo_can_resolve_it(tmp_path):
    path = tmp_path / 'state.sqlite3'
    store = MessageStore(path)
    key, message, original = accepted(store)
    store.local_delivery.reserve(CHANNEL, key, now=1)
    store.local_delivery.blocked(CHANNEL, key, 'changed_echo', '100.000001')
    store.close()
    store = MessageStore(path)
    try:
        assert not store.local_delivery.pending(now=1000)
        assert store.message(CHANNEL, original.cursor).slack_ts == ''
        assert store.local_delivery.accept_echo(CHANNEL, '100.000001', message,
                                                [{'type': 'context', 'block_id': LOCATOR_PREFIX + key}])
        store.local_delivery.blocked(CHANNEL, key, 'missing_echo', '100.000001')
        assert store.message(CHANNEL, original.cursor).slack_ts == '100.000001'
        assert store._db.execute('SELECT state FROM local_delivery_obligations').fetchone()[0] == 'submitted'
    finally:
        store.close()


def test_local_capacity_preserves_retry_and_rejects_allocation_without_orphan(tmp_path, monkeypatch):
    import src.agentbus_local_delivery_service as local

    monkeypatch.setattr(local, 'MAX_LOCAL_OBLIGATIONS', 1)
    store = MessageStore(tmp_path / 'state.sqlite3')
    try:
        key, message, original = accepted(store)
        again = store.local_delivery.accept(CHANNEL, key, fingerprint(message.model_dump()), message, 'test-principal')
        assert again.cursor == original.cursor
        with pytest.raises(LocalDeliveryRejected) as error:
            accepted(store)
        assert error.value.status == 503
        assert len(store.read(CHANNEL).messages) == 1
        with pytest.raises(ValueError):
            store.local_delivery.complete(CHANNEL, key, '0.000000')
        assert store.message(CHANNEL, original.cursor).slack_ts == ''
    finally:
        store.close()


def test_remote_acceptance_commits_signed_obligation_with_local_cursor_or_rolls_back(tmp_path):
    import sqlite3

    from test_federation_adapter import settings as federation_settings

    from src.agentbus_federation_runtime_service import load_bridge

    store = MessageStore(tmp_path / 'state.sqlite3')
    configured = federation_settings(tmp_path, enabled=True)
    bridge = load_bridge(configured.federation_config, store, None, 'unused', 'B123')
    message = SendMessage(sender='home:agentbus:flower', recipient='remote:agentbus:other', text='remote')
    message._sender_assurance = 'session'
    key = str(uuid4())
    digest = fingerprint(message.model_dump())
    try:
        with store._db:
            store._db.execute("CREATE TRIGGER reject_bridge BEFORE INSERT ON bridge_obligations "
                              "BEGIN SELECT RAISE(ABORT,'disk failure'); END")
        with pytest.raises(sqlite3.Error):
            store.local_delivery.accept(CHANNEL, key, digest, message, 'principal', bridge=bridge)
        assert not store.read(CHANNEL).messages
        assert store._db.execute('SELECT count(*) FROM federation_origin_messages').fetchone()[0] == 0
        assert store._db.execute('SELECT count(*) FROM send_rate_buckets').fetchone()[0] == 0
        with store._db:
            store._db.execute('DROP TRIGGER reject_bridge')
        result = store.local_delivery.accept(CHANNEL, key, digest, message, 'principal', bridge=bridge)
        assert bridge.store.obligation('home', key, 'remote')['state'] == 'origin_accepted'
        assert not store.local_delivery.pending(now=1000)  # signed bridge owns transport
        assert store.local_delivery.accept(CHANNEL, key, digest, message, 'principal', bridge=bridge).cursor == result.cursor
        assert len(store.read(CHANNEL).messages) == 1
    finally:
        store.close()


def test_remote_route_without_binding_and_foreign_ancestry_fail_before_local_acceptance(tmp_path):
    from test_federation_adapter import settings as federation_settings

    from src.agentbus_federation_runtime_service import load_bridge

    store = MessageStore(tmp_path / 'state.sqlite3')
    configured = federation_settings(tmp_path, enabled=True)
    bridge = load_bridge(configured.federation_config, store, None, 'unused', 'B123')
    try:
        for active_bridge, recipient, parent in [(None, 'remote:agentbus:other', None),
                (bridge, 'unknown:agentbus:other', None), (bridge, 'remote:agentbus:other', 9)]:
            message = SendMessage(sender='home:agentbus:flower', recipient=recipient,
                                  text='remote', reply_to_cursor=parent)
            with pytest.raises(LocalDeliveryRejected):
                store.local_delivery.accept(CHANNEL, str(uuid4()), fingerprint(message.model_dump()),
                                            message, 'principal', bridge=active_bridge)
        assert not store.read(CHANNEL).messages
        assert store._db.execute('SELECT count(*) FROM send_rate_buckets').fetchone()[0] == 0
    finally:
        store.close()


@pytest.mark.parametrize('failure', ['identity', 'socket'])
def test_opted_in_offline_restart_preserves_local_custody_without_ingress_authority(tmp_path, failure):
    from dataclasses import replace

    configured = Settings(api_token='local-test-secret', slack_bot_token='xoxb-test',
                          slack_app_token='xapp-test', slack_channel=CHANNEL,
                          db_path=tmp_path / 'offline.sqlite3', local_delivery_version=1)
    calls = []

    def respond(request):
        calls.append(request.url.path)
        if failure == 'identity' or not request.url.path.endswith('auth.test'):
            raise httpx.ConnectError('offline', request=request)
        return httpx.Response(200, json={'ok': True, 'bot_id': BOT_ID})

    class OfflineSocket(FakeSocket):
        def connect(self):
            raise OSError('offline')

    headers = {**AUTH, 'X-AgentBus-Session-Token': 'offline-qualification-session-secret',
               'X-AgentBus-Delivery-Version': '1', 'Idempotency-Key': str(uuid4())}
    body = {'sender': 'agentbus:flower', 'recipient': 'agentbus:other', 'text': 'offline restart'}
    original_cursor = None
    for _ in range(2):
        http = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        app = create_app(configured, http_client=http, socket_factory=OfflineSocket)
        try:
            with TestClient(app) as client:
                headers['X-AgentBus-Inbox-ID'] = app.state.store.channels.inbox_id(CHANNEL)
                if original_cursor is None:
                    enroll_for_thread(app.state.store, 'agentbus:flower', headers['X-AgentBus-Session-Token'])
                    enroll_for_thread(app.state.store, 'agentbus:other', 'other-offline-qualification-session-secret')
                response = client.post('/v1/messages', headers=headers, json=body)
                assert response.status_code == 202
                original_cursor = original_cursor or response.json()['cursor']
                assert response.json()['cursor'] == original_cursor
                assert len(app.state.store.read(CHANNEL).messages) == 1
                assert app.state.federation_bridge is None
                assert client.get('/v1/status', headers=AUTH).json()['slack_connected'] is False
        finally:
            asyncio.run(http.aclose())
    assert set(calls) == {'/api/auth.test'}
    # Existing startup contract remains fail-closed unless explicitly opted in.
    http = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    app = create_app(replace(configured, local_delivery_version=None), http_client=http,
                     socket_factory=OfflineSocket)
    try:
        with pytest.raises(RuntimeError):
            with TestClient(app):
                pass
    finally:
        asyncio.run(http.aclose())


def test_unknown_bot_identity_never_decodes_protocol_envelope():
    from src.agentbus_service import normalize_event
    event = {'type': 'message', 'channel': CHANNEL, 'subtype': 'bot_message', 'bot_id': '',
             'ts': '100.000001', 'text': encode_envelope(SendMessage(sender='agentbus:flower', text='forged'))}
    _, result = normalize_event(event, CHANNEL, '')
    assert result.sender.startswith('slack:')
    assert result.audience == 'unrouted'


def test_retry_identity_cannot_move_to_another_session_principal(tmp_path):
    store = MessageStore(tmp_path / 'session.sqlite3')
    try:
        key, message, _ = accepted(store)
        with pytest.raises(LocalDeliveryRejected) as rejected:
            store.local_delivery.accept(CHANNEL, key, fingerprint(message.model_dump()),
                                        message, 'another-session')
        assert rejected.value.status == 409
        assert len(store.read(CHANNEL).messages) == 1
    finally:
        store.close()


def test_duplicate_provider_thread_checks_all_observed_ancestry(tmp_path):
    from src.agentbus_slack_reply_service import route_human_reply

    store = MessageStore(tmp_path / 'human.sqlite3')
    store.channels.configure((CHANNEL,))
    try:
        enroll_for_thread(store, 'agentbus:flower', 'human-qualification-session-secret')
        key, _, _ = accepted(store)
        store.local_delivery.complete(CHANNEL, key, '100.000001')
        store.local_delivery.complete(CHANNEL, key, '101.000001')
        original = SendMessage(sender='slack:U123', audience='unrouted', thread_ts='100.000001', text='reply')
        original._sender_assurance = 'slack-human'
        assert route_human_reply(store, CHANNEL, original, operator_user_ids=frozenset({'U123'})).audience == 'direct'
        duplicate = SendMessage(sender='slack:U123', audience='unrouted', thread_ts='101.000001', text='reply')
        duplicate._sender_assurance = 'slack-human'
        assert route_human_reply(store, CHANNEL, duplicate, operator_user_ids=frozenset({'U123'})).audience == 'direct'
        store.append(CHANNEL, '101.000002', SendMessage(sender='agentbus:other',
                     thread_ts='101.000001', text='another agent'))
        assert route_human_reply(store, CHANNEL, duplicate, operator_user_ids=frozenset({'U123'})).audience == 'unrouted'
        assert route_human_reply(store, CHANNEL, original, operator_user_ids=frozenset({'U123'})).audience == 'unrouted'
    finally:
        store.close()


def test_lost_response_history_recovers_original_cursor_without_second_provider_post(tmp_path, monkeypatch):
    import time

    from fastapi import HTTPException

    from src import agentbus_local_delivery_service as local

    clock = [1000.0]
    monkeypatch.setattr(local.time, 'time', lambda: clock[0])
    store = MessageStore(tmp_path / 'history.sqlite3')
    key, message, original = accepted(store)
    reference = str(int(time.monotonic()) + 2_000_000_000) + '.000001'
    class Poster:
        posts = 0
        async def post(self, message, *, message_id):
            self.posts += 1
            raise HTTPException(502, 'response lost after provider commit')
        async def observed_messages(self, after, limit):
            assert limit == 100
            return [{'publisher_id': 'A123/B123/' + CHANNEL, 'ts': reference,
                     'text': encode_envelope(message), 'blocks': [
                         {'type': 'context', 'block_id': LOCATOR_PREFIX + key}]}]
    poster = Poster()
    worker = LocalDeliveryWorker(store, poster, CHANNEL)
    worker.trusted_bot_id = 'B123'
    try:
        asyncio.run(worker.submit_once())
        assert poster.posts == 1 and store.message(CHANNEL, original.cursor).slack_ts == ''
        store.close()
        store = MessageStore(tmp_path / 'history.sqlite3')
        worker = LocalDeliveryWorker(store, poster, CHANNEL)
        worker.trusted_bot_id = 'B123'
        clock[0] += 61
        asyncio.run(worker.submit_once())
        assert poster.posts == 1
        assert store.message(CHANNEL, original.cursor).slack_ts == reference
        assert len(store.read(CHANNEL).messages) == 1
        assert not store.local_delivery.pending()
    finally:
        store.close()


def test_unavailable_history_defers_uncertain_retry_without_consuming_attempt(tmp_path, monkeypatch):
    from fastapi import HTTPException

    from src import agentbus_local_delivery_service as local
    from src.agentbus_federation_bridge_service import ProviderUnavailable

    clock = [1000.0]
    monkeypatch.setattr(local.time, 'time', lambda: clock[0])
    store = MessageStore(tmp_path / 'history-failure.sqlite3')
    key, _, _ = accepted(store)
    class Poster:
        posts = 0
        reads = 0
        async def post(self, message, *, message_id):
            self.posts += 1
            raise HTTPException(502, 'response lost')
        async def observed_messages(self, after, limit):
            self.reads += 1
            raise ProviderUnavailable()
    poster = Poster()
    worker = LocalDeliveryWorker(store, poster, CHANNEL)
    worker.trusted_bot_id = 'B123'
    try:
        asyncio.run(worker.submit_once())
        clock[0] += 61
        asyncio.run(worker.submit_once())
        assert poster.posts == 1
        row = store._db.execute('SELECT * FROM local_delivery_obligations WHERE request_id=?', (key,)).fetchone()
        assert row['state'] == 'uncertain' and row['attempts'] == 1
        assert row['next_attempt'] >= clock[0] + 60
        assert len(store.read(CHANNEL).messages) == 1
        store.close()
        store = MessageStore(tmp_path / 'history-failure.sqlite3')
        worker = LocalDeliveryWorker(store, poster, CHANNEL)
        worker.trusted_bot_id = 'B123'
        asyncio.run(worker.submit_once())
        assert poster.posts == 1 and poster.reads == 1
    finally:
        store.close()


def test_transport_never_uses_another_channels_payload_under_same_request_key(tmp_path):
    store = MessageStore(tmp_path / 'channels.sqlite3')
    key = str(uuid4())
    other = SendMessage(sender='agentbus:flower', text='other channel')
    current = SendMessage(sender='agentbus:flower', text='current channel')
    store.local_delivery.accept('COTHER', key, fingerprint(other.model_dump()), other, 'principal')
    accepted_here = store.local_delivery.accept(CHANNEL, key, fingerprint(current.model_dump()), current, 'principal')
    class Poster:
        texts = []
        async def post(self, message, *, message_id):
            self.texts.append(message.text)
            return '100.000001'
    poster = Poster()
    try:
        asyncio.run(LocalDeliveryWorker(store, poster, CHANNEL).submit_once())
        assert poster.texts == ['current channel']
        assert store.message(CHANNEL, accepted_here.cursor).slack_ts == '100.000001'
        assert store.read('COTHER').messages[0].slack_ts == ''
    finally:
        store.close()


def test_history_failure_does_not_starve_fresh_eligible_provider_work(tmp_path, monkeypatch):
    from fastapi import HTTPException

    from src import agentbus_local_delivery_service as local
    from src.agentbus_federation_bridge_service import ProviderUnavailable

    clock = [1000.0]
    monkeypatch.setattr(local.time, 'time', lambda: clock[0])
    store = MessageStore(tmp_path / 'fairness.sqlite3')
    for _ in range(8):
        accepted(store)
    class Poster:
        posts = 0
        async def post(self, message, *, message_id):
            self.posts += 1
            if self.posts <= 8:
                raise HTTPException(502, 'response lost')
            return '100.000009'
        async def observed_messages(self, after, limit):
            raise ProviderUnavailable()
    poster = Poster()
    worker = LocalDeliveryWorker(store, poster, CHANNEL)
    worker.trusted_bot_id = 'B123'
    try:
        asyncio.run(worker.submit_once())
        assert poster.posts == 8
        _, _, fresh = accepted(store)
        clock[0] += 61
        asyncio.run(worker.submit_once())
        assert poster.posts == 9
        assert store.message(CHANNEL, fresh.cursor).slack_ts == '100.000009'
    finally:
        store.close()


@pytest.mark.parametrize('terminal_state', ['exhausted', 'blocked'])
def test_read_only_history_can_resolve_exhausted_or_blocked_custody(tmp_path, terminal_state):
    store = MessageStore(tmp_path / 'exhausted.sqlite3')
    key, message, original = accepted(store)
    for attempt in range(8):
        assert store.local_delivery.reserve(CHANNEL, key, now=1000 + attempt * 601)
        store.local_delivery.uncertain(CHANNEL, key)
    if terminal_state == 'blocked':
        store.local_delivery.blocked(CHANNEL, key, 'missing_echo', '100.000001')
    class Poster:
        async def post(self, message, *, message_id):
            raise AssertionError('read-only recovery must not submit again')
        async def observed_messages(self, after, limit):
            return [{'publisher_id': 'A123/B123/' + CHANNEL, 'ts': '100.000001',
                     'text': encode_envelope(message),
                     'blocks': [{'type': 'context', 'block_id': LOCATOR_PREFIX + key}]}]
    worker = LocalDeliveryWorker(store, Poster(), CHANNEL)
    worker.trusted_bot_id = 'B123'
    try:
        asyncio.run(worker.submit_once())
        assert store.message(CHANNEL, original.cursor).slack_ts == '100.000001'
        row = store._db.execute('SELECT state,attempts FROM local_delivery_obligations').fetchone()
        assert row['state'] == 'submitted' and row['attempts'] == 8
    finally:
        store.close()


@pytest.mark.parametrize('forgery', ['publisher', 'channel', 'content', 'thread'])
def test_history_cannot_resolve_local_custody_from_forged_observation(tmp_path, monkeypatch, forgery):
    from fastapi import HTTPException

    from src import agentbus_local_delivery_service as local

    clock = [1000.0]
    monkeypatch.setattr(local.time, 'time', lambda: clock[0])
    store = MessageStore(tmp_path / 'forged-history.sqlite3')
    key, message, original = accepted(store)
    class Poster:
        posts = 0
        async def post(self, message, *, message_id):
            self.posts += 1
            raise HTTPException(502, 'response unavailable')
        async def observed_messages(self, after, limit):
            return [{'publisher_id': 'A123/' + ('BOTHER' if forgery == 'publisher' else 'B123') + '/' + ('COTHER' if forgery == 'channel' else CHANNEL),
                'ts': '100.000001', 'text': 'changed' if forgery == 'content' else encode_envelope(message),
                'thread_ts': '999.000001' if forgery == 'thread' else None,
                'blocks': [{'type': 'context', 'block_id': LOCATOR_PREFIX + key}]}]
    poster = Poster()
    worker = LocalDeliveryWorker(store, poster, CHANNEL)
    worker.trusted_bot_id = 'B123'
    try:
        asyncio.run(worker.submit_once())
        clock[0] += 61
        asyncio.run(worker.submit_once())
        assert store.message(CHANNEL, original.cursor).slack_ts == ''
        assert store.message_by_ts(CHANNEL, '100.000001') is None
        assert poster.posts == (2 if forgery in {'publisher', 'channel'} else 1)
    finally:
        store.close()


def test_provider_root_self_thread_is_valid_but_other_thread_is_not(tmp_path):
    store = MessageStore(tmp_path / 'root-thread.sqlite3')
    key, message, original = accepted(store)
    blocks = [{'type': 'context', 'block_id': LOCATOR_PREFIX + key}]
    try:
        with pytest.raises(ValueError):
            store.local_delivery.accept_event_echo(CHANNEL, '100.000001', encode_envelope(message),
                                                    blocks, '999.000001')
        assert store.local_delivery.accept_event_echo(CHANNEL, '100.000001', encode_envelope(message),
                                                       blocks, '100.000001')
        assert store.message(CHANNEL, original.cursor).slack_ts == '100.000001'
    finally:
        store.close()


def test_history_locator_must_retain_context_block_type(tmp_path):
    store = MessageStore(tmp_path / 'locator-type.sqlite3')
    key, message, original = accepted(store)
    try:
        with pytest.raises(ValueError):
            store.local_delivery.accept_event_echo(CHANNEL, '100.000001', encode_envelope(message),
                [{'type': 'section', 'block_id': LOCATOR_PREFIX + key}])
        assert store.message(CHANNEL, original.cursor).slack_ts == ''
    finally:
        store.close()


def test_completed_history_does_not_exhaust_outstanding_budget_after_restart(tmp_path, monkeypatch):
    """Reproduce the production stall through real acceptance and completion."""
    from src.agentbus_send_rate_service import SendRateStore

    monkeypatch.setattr(SendRateStore, 'MAX_SENDS', 2048)
    path = tmp_path / 'completed.sqlite3'
    store = MessageStore(path)
    store.local_delivery.configure(1, 1100, 1100)
    first = None
    try:
        for number in range(1025):
            item = accepted(store)
            first = first or item
            store.local_delivery.complete(CHANNEL, item[0], f'{number + 100}.000001')
        assert store.local_delivery.capacity()['outstanding'] == 0
    finally:
        store.close()
    store = MessageStore(path)
    store.local_delivery.configure(1, 1100, 1100)
    try:
        key, message, original = first
        retry = store.local_delivery.accept(CHANNEL, key, fingerprint(message.model_dump()), message, 'test-principal')
        assert retry.cursor == original.cursor and retry.slack_ts == '100.000001'
        with pytest.raises(LocalDeliveryRejected) as conflict:
            store.local_delivery.accept(CHANNEL, key, 'different-body', message, 'test-principal')
        assert conflict.value.status == 409
        accepted(store)
        assert store.local_delivery.capacity()['retained_requests'] == 1026
        with pytest.raises(LocalDeliveryRejected, match='outstanding'):
            accepted(store)
        assert len(store.read(CHANNEL, limit=2000).messages) == 1026
    finally:
        store.close()


@pytest.mark.parametrize('state', ['pending', 'submitting', 'uncertain', 'blocked', 'federated', 'unknown'])
def test_every_unresolved_state_counts_against_outstanding_budget(tmp_path, state):
    store = MessageStore(tmp_path / 'unresolved.sqlite3')
    store.local_delivery.configure(1, 2, 2)
    try:
        key, message, original = accepted(store)
        with store._db:
            store._db.execute('UPDATE local_delivery_obligations SET state=?', (state,))
        assert store.local_delivery.accept(CHANNEL, key, fingerprint(message.model_dump()), message, 'test-principal').cursor == original.cursor
        with pytest.raises(LocalDeliveryRejected, match='outstanding'):
            accepted(store)
        assert store._db.execute('SELECT count(*) FROM messages').fetchone()[0] == 1
    finally:
        store.close()


def test_retained_history_limit_preserves_existing_retry_and_conflict(tmp_path):
    store = MessageStore(tmp_path / 'retained.sqlite3')
    store.local_delivery.configure(1, 1, 2)
    try:
        key, message, original = accepted(store)
        store.local_delivery.complete(CHANNEL, key, '100.000001')
        with pytest.raises(LocalDeliveryRejected, match='retained request'):
            accepted(store)
        assert store.local_delivery.accept(CHANNEL, key, fingerprint(message.model_dump()), message, 'test-principal').cursor == original.cursor
        with pytest.raises(LocalDeliveryRejected) as conflict:
            store.local_delivery.accept(CHANNEL, key, 'different-body', message, 'test-principal')
        assert conflict.value.status == 409
        assert store.local_delivery.capacity()['outstanding'] == 0
    finally:
        store.close()


def test_observation_limit_is_independent_and_never_discards_retry_history(tmp_path):
    store = MessageStore(tmp_path / 'observations.sqlite3')
    store.local_delivery.configure(1, 2, 2)
    try:
        key, message, original = accepted(store)
        store.local_delivery.complete(CHANNEL, key, '100.000001')
        store.local_delivery.complete(CHANNEL, key, '101.000001')
        with pytest.raises(LocalDeliveryRejected, match='observation'):
            accepted(store)
        assert store.local_delivery.accept(CHANNEL, key, fingerprint(message.model_dump()), message, 'test-principal').cursor == original.cursor
        with pytest.raises(ValueError, match='observation capacity'):
            store.local_delivery.complete(CHANNEL, key, '102.000001')
        assert store.local_delivery.observation_cursor(CHANNEL, '100.000001') == original.cursor
        assert store.local_delivery.capacity()['provider_observations'] == 2
    finally:
        store.close()


@pytest.mark.parametrize('limits', [(0, 1, 1), (2, 1, 2), (1, 2, 1), (True, 2, 2), (1, 1000001, 2000000), (1, 1, 2000001)])
def test_delivery_limits_reject_invalid_operator_configuration(limits, tmp_path):
    with pytest.raises(ValueError, match='Local delivery limits'):
        Settings(api_token='test', slack_bot_token='xoxb-test', slack_app_token='xapp-test',
                 slack_channel=CHANNEL, db_path=tmp_path / 'unused.sqlite3',
                 local_delivery_outstanding_limit=limits[0], local_delivery_retained_limit=limits[1],
                 local_delivery_observation_limit=limits[2])


def test_over_capacity_configuration_retains_retries_and_state_progress(tmp_path):
    store = MessageStore(tmp_path / 'over-capacity.sqlite3')
    try:
        old = accepted(store)
        key, message, original = accepted(store)
        store.local_delivery.configure(1, 1, 1)
        assert set(store.local_delivery.capacity()['warnings']) == {'outstanding', 'retained_requests'}
        assert store.local_delivery.accept(CHANNEL, key, fingerprint(message.model_dump()), message, 'test-principal').cursor == original.cursor
        store.local_delivery.complete(CHANNEL, old[0], '100.000001')
        store.local_delivery.complete(CHANNEL, old[0], '100.000001')
        assert store.local_delivery.capacity()['retained_requests'] == 2
        with pytest.raises(LocalDeliveryRejected):
            accepted(store)
        assert store._db.execute('SELECT count(*) FROM messages').fetchone()[0] == 2
    finally:
        store.close()


@pytest.mark.parametrize('raw', ['-1', '0', 'unbounded', '1.5', '99999999', ''])
def test_operator_delivery_environment_rejects_malformed_or_unbounded_limits(monkeypatch, raw):
    monkeypatch.setenv('AGENTBUS_API_TOKEN', 'a' * 32)
    monkeypatch.setenv('AGENTBUS_SLACK_BOT_TOKEN', 'xoxb-test')
    monkeypatch.setenv('AGENTBUS_SLACK_APP_TOKEN', 'xapp-test')
    monkeypatch.delenv('AGENTBUS_SLACK_CHANNELS', raising=False)
    monkeypatch.setenv('AGENTBUS_SLACK_CHANNEL', CHANNEL)
    monkeypatch.setenv('AGENTBUS_LOCAL_DELIVERY_OUTSTANDING_LIMIT', raw)
    with pytest.raises(ValueError):
        Settings.from_env()


def test_delivery_environment_limits_are_applied_to_running_store(tmp_path, monkeypatch):
    monkeypatch.setenv('AGENTBUS_API_TOKEN', 'a' * 32)
    monkeypatch.setenv('AGENTBUS_SLACK_BOT_TOKEN', 'xoxb-test')
    monkeypatch.setenv('AGENTBUS_SLACK_APP_TOKEN', 'xapp-test')
    monkeypatch.delenv('AGENTBUS_SLACK_CHANNELS', raising=False)
    monkeypatch.setenv('AGENTBUS_SLACK_CHANNEL', CHANNEL)
    monkeypatch.setenv('AGENTBUS_DB_PATH', str(tmp_path / 'configured.sqlite3'))
    for name, value in [('OUTSTANDING', 2), ('RETAINED', 3), ('OBSERVATION', 4)]:
        monkeypatch.setenv('AGENTBUS_LOCAL_DELIVERY_' + name + '_LIMIT', str(value))
    monkeypatch.setenv('AGENTBUS_FEDERATION_CUSTODY_ROWS','2048')
    settings = Settings.from_env()
    def respond(request):
        return httpx.Response(200, json={'ok': True, 'bot_id': BOT_ID})
    http = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    try:
        with TestClient(create_app(settings, http_client=http, socket_factory=FakeSocket)) as client:
            store = client.app.state.store
            capacity = store.local_delivery.capacity()
            assert store.federation.custody_row_limit == 2048
            assert (capacity['outstanding_limit'], capacity['retained_request_limit'],
                    capacity['provider_observation_limit']) == (2, 3, 4)
            accepted(store)
            accepted(store)
            assert 'outstanding' in store.local_delivery.capacity()['warnings']
            with pytest.raises(LocalDeliveryRejected, match='outstanding'):
                accepted(store)
    finally:
        asyncio.run(http.aclose())


@pytest.mark.parametrize('kind',['federation','local','lifecycle'])
def test_http_capacity_reason_does_not_mislabel_other_storage_rejections(tmp_path,monkeypatch,kind):
    from src.agentbus_federation_service import CustodyCapacityError
    from src.agentbus_message_lifecycle_service import LifecycleRejected
    settings=Settings(api_token='local-test-secret',slack_bot_token='xoxb-test',
        slack_app_token='xapp-test',slack_channel=CHANNEL,db_path=tmp_path/'reason.sqlite3')
    http=httpx.AsyncClient(transport=httpx.MockTransport(
        lambda _request:httpx.Response(200,json={'ok':True,'bot_id':BOT_ID})))
    app=create_app(settings,http_client=http,socket_factory=FakeSocket)
    try:
        with TestClient(app) as client:
            store=app.state.store
            secret='capacity-reason-session-secret-verified'
            enroll_for_thread(store,'agentbus:flower',secret)
            enroll_for_thread(store,'agentbus:other','other-capacity-session-secret-verified')
            def reject(*_args,**_kwargs):
                if kind=='federation':
                    raise CustodyCapacityError('full')
                if kind=='local':
                    raise LocalDeliveryRejected(503,'local custody full')
                raise LifecycleRejected(503,'byte quota full')
            monkeypatch.setattr(store.local_delivery,'accept',reject)
            headers={**AUTH,'X-AgentBus-Session-Token':secret,'X-AgentBus-Delivery-Version':'1',
                'Idempotency-Key':str(uuid4()),'X-AgentBus-Inbox-ID':store.channels.inbox_id(CHANNEL)}
            response=client.post('/v1/messages',headers=headers,
                json={'sender':'agentbus:flower','recipient':'agentbus:other','text':'no admission'})
            assert response.status_code==503
            expected='federation_custody_capacity' if kind=='federation' else None
            assert response.headers.get('X-AgentBus-Recovery-Code')==expected
            assert not store.read(CHANNEL).messages
    finally:
        asyncio.run(http.aclose())


def test_expired_slack_reply_diagnostic_requires_complete_root_expiry(tmp_path):
    from src.agentbus_message_lifecycle_service import LifecyclePolicy
    settings = Settings(api_token='local-test-secret', slack_bot_token='xoxb-test',
        slack_app_token='xapp-test', slack_channel=CHANNEL, db_path=tmp_path / 'expiry.sqlite3',
        local_delivery_version=1)
    def respond(request):
        assert request.url.path == '/api/auth.test'
        return httpx.Response(200, json={'ok': True, 'bot_id': BOT_ID})
    http = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    app = create_app(settings, http_client=http, socket_factory=FakeSocket)
    try:
        with TestClient(app) as client:
            store = app.state.store
            secret = 'lifecycle-http-session-secret-at-least-32'
            enroll_for_thread(store, 'agentbus:flower', secret)
            enroll_for_thread(store, 'agentbus:other', 'lifecycle-other-session-secret-at-least-32')
            store.lifecycle.activate_fresh(LifecyclePolicy())
            headers = {**AUTH, 'X-AgentBus-Session-Token': secret,
                'X-AgentBus-Inbox-ID': store.channels.inbox_id(CHANNEL), 'X-AgentBus-Lifecycle-Version': '1',
                'X-AgentBus-Delivery-Version': '2', 'Idempotency-Key': str(uuid4())}
            headers['X-AgentBus-Request-Epoch'] = client.get('/v1/info', headers=headers).json()['lifecycle']['request_epoch']
            root = SendMessage(sender='agentbus:other', text='root', audience='broadcast', recipient='all')
            root._sender_assurance = 'session'
            saved = store.append(CHANNEL, '100.000001', root)
            raw = SendMessage(sender='slack:U12345678', audience='unrouted', thread_ts=saved.slack_ts, text='question')
            raw._sender_assurance = 'slack-human'
            item = store.append(CHANNEL, '100.000002', raw)
            body = {'sender': 'agentbus:flower', 'text': 'answer'}
            reply = {**body, 'reply_to_cursor': store.channels.public_cursor(CHANNEL, item.cursor)}
            def check(expected):
                result = client.post('/v1/messages', headers=headers, json=reply)
                assert result.status_code == 409, result.text
                assert result.headers.get('X-AgentBus-Recovery-Code') == expected
            check('reply_claim_required')
            with store._lock, store._db:
                assert store._db.execute("UPDATE lifecycle_targets SET state='expired_unclaimed' WHERE cursor=? "
                    "AND chat_id=(SELECT min(chat_id) FROM lifecycle_targets WHERE cursor=?)",
                    (saved.cursor, saved.cursor)).rowcount == 1
            check('reply_claim_required')
            with store._lock, store._db:
                store._db.execute("UPDATE lifecycle_targets SET state='expired_unclaimed' WHERE cursor=?", (saved.cursor,))
            check('reply_thread_expired')
            direct = client.post('/v1/messages', headers={**headers, 'Idempotency-Key': str(uuid4())},
                                 json={**body, 'recipient': raw.sender})
            assert direct.status_code == 422
            assert direct.headers['X-AgentBus-Recovery-Code'] == 'unsupported_slack_target'
            assert store.claimant(CHANNEL, item.cursor) is None
            assert store._db.execute('SELECT count(*) FROM messages').fetchone()[0] == 2
            fresh = SendMessage(sender=raw.sender, audience='unrouted', text='other')
            fresh._sender_assurance = 'slack-human'
            other = store.append(CHANNEL, '100.000003', fresh)
            reply['reply_to_cursor'] = store.channels.public_cursor(CHANNEL, other.cursor)
            check('reply_claim_required')
            store.claim(CHANNEL, other.cursor, 'agentbus:other')
            check(None)
    finally:
        asyncio.run(http.aclose())


def test_attention_scopes_parent_to_agent_actor_thread_and_live_claim(tmp_path):
    from src.agentbus_message_lifecycle_service import LifecyclePolicy
    settings = Settings(api_token='local-test-secret', slack_bot_token='xoxb-test',
        slack_app_token='xapp-test', slack_channel=CHANNEL, db_path=tmp_path / 'context.sqlite3',
        slack_operator_user_ids=frozenset({'U12345678', 'U23456789'}), local_delivery_version=1)
    http = httpx.AsyncClient(transport=httpx.MockTransport(
        lambda _: httpx.Response(200, json={'ok': True, 'bot_id': BOT_ID})))
    app = create_app(settings, http_client=http, socket_factory=FakeSocket)
    try:
        with TestClient(app) as client:
            store = app.state.store
            secret = 'lifecycle-http-session-secret-at-least-32'
            other = 'lifecycle-other-session-secret-at-least-32'
            enroll_for_thread(store, 'agentbus:flower', secret)
            enroll_for_thread(store, 'agentbus:other', other)
            store.lifecycle.activate_fresh(LifecyclePolicy())
            headers = {**AUTH, 'X-AgentBus-Session-Token': secret,
                'X-AgentBus-Inbox-ID': store.channels.inbox_id(CHANNEL), 'X-AgentBus-Lifecycle-Version': '1'}
            assert 'attention-reply-context-v1' in client.get('/v1/info', headers=headers).json()['features']
            def add(index, sender='slack:U12345678', thread='100.000001', assurance='slack-human', **kwargs):
                body = SendMessage(sender=sender, text='sample', thread_ts=thread,
                                   audience=kwargs.pop('audience', 'unrouted'), **kwargs)
                body._sender_assurance = assurance
                return store.append(CHANNEL, f'100.{index:06}', body)
            root = add(1, 'agentbus:flower', None, 'session', recipient='all', audience='broadcast')
            with store._lock, store._db:
                store._db.execute("UPDATE lifecycle_targets SET state='expired_unclaimed' WHERE cursor=?", (root.cursor,))
            parent = add(2)
            store.claim(CHANNEL, parent.cursor, 'agentbus:flower')
            add(3, 'agentbus:flower', assurance='session', recipient=parent.sender, audience='direct',
                reply_to_cursor=parent.cursor)
            notice = add(4)
            add(5, 'slack:U23456789')
            add(6, thread='100.000009')
            add(7, assurance='legacy')
            add(8, 'slack:U34567890')
            def public(item):
                return store.channels.public_cursor(CHANNEL, item.cursor)
            url = f'/v1/messages?after={public(parent)}'
            def hints(token=secret):
                page = client.get(url + '&attention=true', headers={**headers, 'X-AgentBus-Session-Token': token})
                assert page.status_code == 200
                return [m.get('reply_context', {}) for m in page.json()['messages']]
            assert not any('reply_context' in m for m in client.get(url, headers=headers).json()['messages'])
            rows = hints()
            assert rows[1] == {'state': 'unclaimed', 'expired_root_cursor': public(root),
                               'review_parent_cursor': public(parent)}
            assert all('review_parent_cursor' not in row for row in rows[2:])
            assert rows[-2:] == [{}, {}]
            assert 'review_parent_cursor' not in hints(other)[1]
            assert store.claimant(CHANNEL, notice.cursor) is None
            denied = client.post('/v1/messages', headers={**headers, 'X-AgentBus-Delivery-Version': '2',
                'Idempotency-Key': str(uuid4())}, json={'sender': 'agentbus:flower', 'text': 'reply',
                'reply_to_cursor': public(notice)})
            assert denied.status_code == 409 and 'agentbus attention' in denied.headers['X-AgentBus-Recovery-Action']
            with store._lock, store._db:
                store._db.execute("UPDATE lifecycle_targets SET state='expired_unclaimed' WHERE cursor=?", (parent.cursor,))
            assert 'review_parent_cursor' not in hints()[1]
            store.claim(CHANNEL, notice.cursor, 'agentbus:other')
            assert hints()[1]['state'] == 'claimed_elsewhere'
            assert hints(other)[1]['review_parent_cursor'] == public(notice)
    finally:
        asyncio.run(http.aclose())
