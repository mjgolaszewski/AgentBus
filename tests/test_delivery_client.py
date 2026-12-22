"""Delivery negotiation preserves old servers and provides a retry identity on uncertainty."""
from uuid import UUID

import pytest

from src.agentbus_parser_client import parse_args
from src.agentbus_transport_client import ClientError


@pytest.mark.parametrize('path,status,expected', [
    ('/v1/publications', 403, 'ordinary enrollment or rename does not grant publishing permission'),
    ('/v1/publications/original', 409, 'original profile'),
    ('/v1/messages', 403, 'Do not borrow credentials'),
    ('/v1/messages', 410, 'Missing history does not prove nonacceptance'),
    ('/v1/messages', 503, 'do not resend blindly'),
])
def test_transport_safe_recovery_has_action_without_echoing_untrusted_details(monkeypatch, path, status, expected):
    import io
    from urllib.error import HTTPError

    from src import agentbus_transport_client as transport

    class Opener:
        def open(self, *_args, **_kwargs):
            raise HTTPError('http://localhost', status, 'secret-provider-reason',
                            {'Retry-After': 'secret-header-value', 'X-AgentBus-Recovery-Code': 'secret-code'},
                            io.BytesIO(b'secret-response-body'))
    monkeypatch.setattr(transport, 'build_opener', lambda *_: Opener())
    with pytest.raises(ClientError) as caught:
        transport.api({'AGENTBUS_URL': 'http://localhost', 'AGENTBUS_API_TOKEN': 'secret-token'}, path)
    assert expected in str(caught.value)
    assert 'secret-' not in str(caught.value)
    assert caught.value.acceptance == 'unknown'


def test_error_context_preserves_structured_recovery_without_replacing_request():
    key = '11111111-1111-4111-8111-111111111111'
    original = ClientError('safe failure', status=503, recovery_code='federation_custody_capacity',
        request_id=key, diagnostic_code='federation_custody_capacity', recovery_hint='Ask the custodian; preserve original custody.')
    contextual = original.with_context('same failure with command context')
    assert contextual.status == 503 and contextual.request_id == key
    assert contextual.recovery_code == contextual.diagnostic_code == 'federation_custody_capacity'
    assert contextual.acceptance == 'unknown' and contextual.recovery_hint == original.recovery_hint
    assert str(original) == 'safe failure'


def test_missing_error_headers_still_give_safe_recovery(monkeypatch):
    from urllib.error import HTTPError

    from src import agentbus_transport_client as transport

    class Opener:
        def open(self, *_args, **_kwargs):
            raise HTTPError('http://localhost', 503, 'untrusted error', None, None)
    monkeypatch.setattr(transport, 'build_opener', lambda *_: Opener())
    with pytest.raises(ClientError) as caught:
        transport.api({'AGENTBUS_URL': 'http://localhost', 'AGENTBUS_API_TOKEN': 'private-token'}, '/v1/info')
    assert caught.value.diagnostic_code == 'service_unavailable'
    assert 'service custodian' in str(caught.value) and 'untrusted' not in str(caught.value)


@pytest.mark.parametrize('body,expected', [
    (b'{"detail":{"code":"lifecycle_disabled","message":"secret-provider-body"}}', 'lifecycle_disabled'),
    (b'{"detail":{"code":"secret-provider-code"}}', 'request_failed'),
    (b'[]', 'request_failed'),
    (b'secret-' * 1000, 'request_failed'),
], ids=['known', 'unknown', 'malformed', 'oversized'])
def test_only_bounded_known_lifecycle_error_code_is_interpreted(monkeypatch, body, expected):
    import io
    from urllib.error import HTTPError

    from src import agentbus_transport_client as transport
    class Opener:
        def open(self, *_args, **_kwargs):
            raise HTTPError('http://localhost', 404, 'secret-reason', {}, io.BytesIO(body))
    monkeypatch.setattr(transport, 'build_opener', lambda *_: Opener())
    with pytest.raises(ClientError) as caught:
        transport.api({'AGENTBUS_URL':'http://localhost','AGENTBUS_API_TOKEN':'private-token'}, '/v1/messages/42/outcome')
    assert caught.value.diagnostic_code == expected and caught.value.acceptance == 'unknown'
    assert 'secret-' not in str(caught.value)
    if expected == 'lifecycle_disabled':
        assert 'original authored UUID' in caught.value.recovery_hint


def test_enrollment_expiry_context_keeps_recovery_metadata():
    from src.agentbus_enrollment_client import _submit_enrollment
    def rejected(*_args):
        raise ClientError('safe expiry', status=403, recovery_code='enrollment_request_expired',
            diagnostic_code='enrollment_request_expired', recovery_hint='Preserve staged enrollment.')
    with pytest.raises(ClientError) as caught:
        _submit_enrollment({}, {}, 'local:demo:writer', rejected)
    assert caught.value.diagnostic_code == caught.value.recovery_code == 'enrollment_request_expired'
    assert caught.value.recovery_hint == 'Preserve staged enrollment.'
    assert '--new-enrollment-request' in str(caught.value)


@pytest.mark.parametrize('path', ['/v1/requests/{key}/outcome', '/v1/publications/{key}'])
def test_failed_receipt_lookup_keeps_own_original_uuid(monkeypatch, path):
    from urllib.error import HTTPError

    from src import agentbus_transport_client as transport
    key = '11111111-1111-4111-8111-111111111111'
    class Opener:
        def open(self, *_args, **_kwargs):
            raise HTTPError('http://localhost', 403, 'private-provider-reason', {}, None)
    monkeypatch.setattr(transport, 'build_opener', lambda *_: Opener())
    with pytest.raises(ClientError) as caught:
        transport.api({'AGENTBUS_URL':'http://localhost','AGENTBUS_API_TOKEN':'private-token'}, path.format(key=key))
    assert caught.value.request_id == key and key in str(caught.value)
    assert caught.value.acceptance == 'unknown' and 'private-' not in str(caught.value)


def test_joined_send_negotiates_durable_custody_and_reports_retry_identity(monkeypatch):
    from src.agentbus_delivery_client import send_command

    values = {'_AGENTBUS_DELIVERY_VERSION': '1'}
    profile = {'inbox_id': 'inbox-one', 'repo': 'agentbus', 'participation': {'session_secret': 'private-session'}}
    calls = []
    def post(_values, path, payload, **kwargs):
        calls.append((path, payload, kwargs))
        raise ClientError('response lost')
    ns = parse_args(['send', '--identity', 'agentbus:flower', '--to', 'agentbus:other', 'hello'])
    with pytest.raises(ClientError, match='--message-id') as failed:
        send_command(ns, values, lambda *_: (profile, {}), lambda value: value, post)
    key = calls[0][2]['delivery_key']
    assert str(UUID(key)) == key and key in str(failed.value)
    assert 'private-session' not in str(failed.value)
    ns = parse_args(['send', '--identity', 'agentbus:flower', '--to', 'agentbus:other',
                     '--message-id', key, 'hello'])
    with pytest.raises(ClientError):
        send_command(ns, values, lambda *_: (profile, {}), lambda value: value, post)
    assert calls[1] == calls[0]


def test_immediate_transport_retains_session_scope_and_rejects_unnegotiated_durable_identity():
    from src.agentbus_delivery_client import send_command

    calls = []
    profile = {'inbox_id': 'inbox-one', 'repo': 'agentbus', 'participation': {'session_secret': 'session'}}
    def post(*args, **kwargs):
        calls.append((args, kwargs))
        return {'cursor': 1}
    ns = parse_args(['reply', '--identity', 'agentbus:flower', '--to-cursor', '1', 'hello'])
    assert send_command(ns, {}, lambda *_: (profile, {}), lambda value: value, post) == {'cursor': 1}
    assert calls[0][1] == {'session_token': 'session', 'inbox_id': 'inbox-one'}
    ns = parse_args(['reply', '--identity', 'agentbus:flower', '--to-cursor', '1',
                     '--message-id', '7d76697d-ed3f-4abf-afc9-45e20312f42a', 'hello'])
    with pytest.raises(ClientError, match='advertise'):
        send_command(ns, {}, lambda *_: (profile, {}), lambda value: value, post)
    assert len(calls) == 1


def test_lifecycle_send_stages_before_network_and_reuses_original_epoch(tmp_path):
    import json

    from src.agentbus_delivery_client import send_command
    values = {'_AGENTBUS_DELIVERY_VERSION':'2', 'AGENTBUS_STATE_DIR':str(tmp_path),
              'AGENTBUS_URL':'http://localhost:8766'}
    profile = {'repo':'agentbus', 'inbox_id':'inbox-one', 'channel':'C111', 'chat_id':'chat-one',
               'service_url':values['AGENTBUS_URL'],
               'participation':{'session_id':'session-one', 'session_secret':'private-session'}}
    info = {'features':['message-lifecycle-v1'], 'lifecycle':{'version':1, 'request_epoch':'a' * 64}}
    calls = []
    def post(_values, path, payload, **kwargs):
        files = list((tmp_path / 'send-requests').glob('*.json'))
        assert len(files) == 1
        staged = json.loads(files[0].read_text())
        assert staged['epoch'] == kwargs['delivery_epoch']
        assert staged['payload'] == payload
        assert 'private-session' not in files[0].read_text()
        calls.append(kwargs)
        raise ClientError('lost response')
    ns = parse_args(['send', '--identity','agentbus:flower','--to','agentbus:other','hello'])
    with pytest.raises(ClientError, match='--message-id'):
        send_command(ns, values, lambda *_:(profile,info), lambda value:value, post)
    key = calls[0]['delivery_key']
    info['lifecycle']['request_epoch'] = 'b' * 64
    ns = parse_args(['send','--identity','agentbus:flower','--to','agentbus:other','--message-id',key,'hello'])
    with pytest.raises(ClientError):
        send_command(ns, values, lambda *_:(profile,info), lambda value:value, post)
    assert calls[0] == calls[1] and calls[1]['delivery_epoch'] == 'a' * 64
    ns.text = 'changed'
    with pytest.raises(ClientError, match='evidence retained'):
        send_command(ns, values, lambda *_:(profile,info), lambda value:value, post)
    assert len(calls) == 2


def test_lifecycle_stage_missing_or_symlink_fails_before_submission(tmp_path):
    from src.agentbus_lifecycle_client import request_stage
    values = {'AGENTBUS_STATE_DIR':str(tmp_path),'AGENTBUS_URL':'http://localhost:8766'}
    profile = {'service_url':values['AGENTBUS_URL'],'inbox_id':'one','channel':'C111',
               'chat_id':'chat','participation':{'session_id':'session'}}
    with pytest.raises(ClientError, match='missing'):
        request_stage(values, profile, 'old-id', {}, 'a' * 64, existing=True)
    directory = tmp_path / 'send-requests'
    directory.rmdir()
    directory.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ClientError, match='symbolic links'):
        request_stage(values, profile, 'new-id', {}, 'a' * 64)


def test_work_receipt_is_stable_across_retry_and_bound_to_session():
    from copy import deepcopy

    from src.agentbus_lifecycle_client import message_command
    values = {'AGENTBUS_URL':'http://localhost:8766'}
    profile = {'service_url':values['AGENTBUS_URL'],'inbox_id':'one','channel':'C111',
               'chat_id':'chat','participation':{'session_id':'session','session_secret':'private'}}
    calls = []
    def post(*args, **kwargs):
        calls.append((args, kwargs))
        return {'state':'picked_up'}
    ns = parse_args(['pickup','--identity','agentbus:flower','--cursor','7'])
    message_command(ns, values, profile, api_call=post)
    message_command(ns, values, profile, api_call=post)
    assert calls[0] == calls[1]
    token = calls[0][0][2]['receipt_id']
    ns.command = 'complete'
    message_command(ns, values, profile, api_call=post)
    assert calls[2][0][2]['receipt_id'] == token
    replacement = deepcopy(profile)
    replacement['participation']['session_id'] = 'replacement'
    message_command(ns, values, replacement, api_call=post)
    assert calls[3][0][2]['receipt_id'] != token


def test_cached_wake_refs_require_current_recipient_outcomes_and_do_not_ack():
    from src.agentbus_lifecycle_client import filter_wake_refs
    values = {'AGENTBUS_URL':'http://localhost:8766'}
    profile = {'service_url':values['AGENTBUS_URL'],'inbox_id':'one','channel':'C111',
               'chat_id':'chat','participation':{'session_id':'session','session_secret':'private'},
               'message_lifecycle_version':1, 'ack_cursor':0}
    requests = []
    states = {1:'expired_unclaimed', 2:'unclaimed', 3:'handled', 4:'recovery_required'}
    def read(_values, path, **kwargs):
        requests.append(path)
        cursor = int(path.split('/')[3])
        return {'cursor':cursor,'scope':'recipient','state':states[cursor],
                'deadline_elapsed':False,'owned_by_this_session':False}
    projection = {}
    refs = ['MESSAGE:1','MESSAGE:2','MESSAGE:3','MESSAGE:4']
    assert filter_wake_refs(values, profile, refs, projection, api_call=read) == ['MESSAGE:2']
    assert projection['lifecycle_terminal_cursors'] == [1,3]
    assert profile['ack_cursor'] == 0
    requests.clear()
    assert filter_wake_refs(values, profile, refs, projection, api_call=read) == ['MESSAGE:2']
    assert len(requests) == 2  # Definitive terminal projections do not repeatedly query or acknowledge.


def test_semantic_receipts_precede_local_ack_and_survive_lost_response():
    from src.agentbus_lifecycle_client import acknowledge_handled
    values = {'AGENTBUS_URL':'http://localhost:8766'}
    profile = {'service_url':values['AGENTBUS_URL'],'inbox_id':'one','channel':'C111', 'identity':'agentbus:flower',
               'chat_id':'chat','participation':{'session_id':'session','session_secret':'private'},
               'message_lifecycle_version':1, 'ack_cursor':0}
    requests = []
    failed = [True]
    def call(_values, path, payload=None, **kwargs):
        if payload is None:
            return {'messages':[{'cursor':1,'lifecycle':{'state':'unclaimed'}},
                                {'cursor':2,'lifecycle':{'state':'legacy_unknown'}}],
                    'next_cursor':2, 'has_more':False}
        requests.append((path, payload))
        if failed[0]:
            raise ClientError('response lost')
        return {'session_id':'session','handled':0,'already_handled':1,'expired_unclaimed':0}
    with pytest.raises(ClientError):
        acknowledge_handled(values, profile, 2, api_call=call)
    assert profile['ack_cursor'] == 0
    failed[0] = False
    result = acknowledge_handled(values, profile, 2, api_call=call)
    assert result['through'] == 2 and result['outcomes']['legacy_unknown'] == 1
    assert requests[0] == requests[1] and profile['ack_cursor'] == 0


def test_claimed_inactive_projection_cannot_be_wake_candidate():
    from src.agentbus_codex_wake_events_client import _candidate
    event = {'kind':'MESSAGE', 'id':'1', 'message':{'sender_assurance':'session', 'audience':'unrouted',
             'action_reason':'claimed by this identity', 'actionable':False}}
    assert _candidate(event, 'agentbus:flower') is None
    event['message']['actionable'] = True
    assert _candidate(event, 'agentbus:flower') == (4, 'MESSAGE:1')
    event['message']['lifecycle'] = {'state':'handled'}
    assert _candidate(event, 'agentbus:flower') is None


@pytest.mark.parametrize('confirmed', [True, False])
def test_transport_negotiation_checks_exact_acceptance_headers(monkeypatch, confirmed):
    import io
    import json

    from src import agentbus_transport_client as transport

    key = '7d76697d-ed3f-4abf-afc9-45e20312f42a'
    requests = []
    class Response(io.BytesIO):
        status = 202
        headers = {'X-AgentBus-Delivery-Version': '1',
                   'Idempotency-Key': key if confirmed else 'changed'}
    class Opener:
        def open(self, request, timeout):
            requests.append(request)
            return Response(json.dumps({'cursor': 1}).encode())
    monkeypatch.setattr(transport, 'build_opener', lambda *_: Opener())
    values = {'AGENTBUS_API_TOKEN': 'ordinary', 'AGENTBUS_URL': 'http://localhost:8766'}
    transport.api(values, '/v1/info')
    assert values['_AGENTBUS_DELIVERY_VERSION'] == '1'
    if confirmed:
        assert transport.api(values, '/v1/messages', {}, session_token='session',
                             delivery_key=key) == {'cursor': 1}
    else:
        with pytest.raises(ClientError, match='did not confirm'):
            transport.api(values, '/v1/messages', {}, session_token='session', delivery_key=key)
    assert requests[-1].get_header('Idempotency-key') == key
    assert requests[-1].get_header('X-agentbus-delivery-version') == '1'
    assert requests[-1].get_header('X-agentbus-session-token') == 'session'


def test_loopback_transport_does_not_initialize_tls_or_follow_redirects(monkeypatch):
    import ssl
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from src import agentbus_transport_client as transport

    paths = []
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            paths.append(self.path)
            if self.path == '/redirect':
                self.send_response(302)
                self.send_header('Location', '/unexpected')
                self.end_headers()
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"status":"ok"}')
        def log_message(self, *_args):
            pass
    def forbidden(*_args, **_kwargs):
        raise AssertionError('Plain loopback HTTP must not load TLS trust')
    monkeypatch.setattr(ssl, 'create_default_context', forbidden)
    monkeypatch.setattr(ssl, '_create_default_https_context', forbidden)
    server = HTTPServer(('127.0.0.1', 0), Handler)
    worker = threading.Thread(target=server.serve_forever)
    worker.start()
    values = {'AGENTBUS_URL': f'http://127.0.0.1:{server.server_port}', 'AGENTBUS_API_TOKEN': 'test'}
    try:
        for _ in range(3):
            assert transport.api(values, '/healthz') == {'status':'ok'}
        with pytest.raises(ClientError, match='HTTP 302'):
            transport.api(values, '/redirect')
        with pytest.raises(ClientError, match='Use HTTPS'):
            transport.api({**values, 'AGENTBUS_URL':'http://remote.invalid'}, '/healthz')
        assert paths == ['/healthz'] * 3 + ['/redirect']
    finally:
        server.shutdown()
        worker.join(2)
        server.server_close()


def test_https_transport_defers_but_preserves_fresh_standard_verified_tls(monkeypatch):
    import ssl
    from urllib.request import Request

    from src import agentbus_transport_client as transport

    original = transport.HTTPSHandler
    handlers = []
    def standard(**kwargs):
        handler = original(**kwargs)
        assert handler._context.verify_mode == ssl.CERT_REQUIRED
        assert handler._context.check_hostname is True
        handlers.append(handler)
        handler.https_open = lambda request: request.full_url
        return handler
    monkeypatch.setattr(transport, 'HTTPSHandler', standard)
    deferred = transport.DeferredHTTPSHandler()
    assert handlers == []
    for _ in range(2):
        assert deferred.https_open(Request('https://service.invalid/healthz')) == 'https://service.invalid/healthz'
    assert len(handlers) == 2 and handlers[0]._context is not handlers[1]._context


# Follow-up regression controls use no Slack or live service.
def _text_bound_context(tmp_path):
    values = {'_AGENTBUS_DELIVERY_VERSION': '2', 'AGENTBUS_STATE_DIR': str(tmp_path),
              'AGENTBUS_URL': 'http://localhost:8766'}
    profile = {'repo': 'agentbus', 'inbox_id': 'inbox-one', 'channel': 'C111', 'chat_id': 'chat-one',
               'service_url': values['AGENTBUS_URL'],
               'participation': {'session_id': 'session-one', 'session_secret': 'private-session'}}
    info = {'features': ['message-lifecycle-v1'],
            'lifecycle': {'version': 1, 'request_epoch': 'a' * 64}}
    return values, profile, info


def _text_bound_command(operation, text):
    if operation == 'reply':
        return parse_args(['reply', '--identity', 'agentbus:flower', '--to-cursor', '1', text])
    return parse_args(['send', '--identity', 'agentbus:flower', '--to', 'agentbus:other',
                       '-' if operation == 'stdin' else text])


@pytest.mark.parametrize('operation', ['send', 'reply', 'stdin'])
@pytest.mark.parametrize('text', ['', 'x' * 6001, '\u00e9' * 6001])
def test_local_text_rejection_never_stages_or_submits(tmp_path, monkeypatch, operation, text):
    import io

    from src.agentbus_delivery_client import send_command

    values, profile, info = _text_bound_context(tmp_path)
    calls = []
    monkeypatch.setattr('sys.stdin', io.StringIO(text))
    ns = _text_bound_command(operation, text)
    with pytest.raises(ClientError, match='1..6000 characters; no message submitted'):
        send_command(ns, values, lambda *_: (profile, info), lambda value: value,
                     lambda *args, **kwargs: calls.append((args, kwargs)))
    assert calls == []
    assert not (tmp_path / 'send-requests').exists()


@pytest.mark.parametrize('operation', ['send', 'reply', 'stdin'])
@pytest.mark.parametrize('character', ['x', '\u00e9'])
def test_text_boundary_counts_characters_and_preserves_custody(tmp_path, monkeypatch, operation, character):
    import io
    import json

    from src.agentbus_delivery_client import send_command
    from src.agentbus_service import MAX_TEXT

    values, profile, info = _text_bound_context(tmp_path)
    text = character * MAX_TEXT
    monkeypatch.setattr('sys.stdin', io.StringIO(text))
    calls = []
    def post(_values, path, payload, **kwargs):
        calls.append((path, payload, kwargs))
        return {'cursor': 1}
    ns = _text_bound_command(operation, text)
    result = send_command(ns, values, lambda *_: (profile, info), lambda value: value, post)
    assert {key: value for key, value in result.items() if key != 'delivery_receipt'} == {'cursor': 1}
    assert result['delivery_receipt']['request_id'] == calls[0][2]['delivery_key']
    assert len(calls) == 1 and calls[0][1]['text'] == text
    stages = list((tmp_path / 'send-requests').glob('*.json'))
    assert len(stages) == 1
    assert json.loads(stages[0].read_text())['payload']['text'] == text


@pytest.mark.parametrize('status', [400, 401, 403, 404, 413, 422])
def test_known_http_rejection_preserves_status_and_stage_without_blind_retry(tmp_path, status):
    import json

    from src.agentbus_delivery_client import send_command

    values, profile, info = _text_bound_context(tmp_path)
    calls = []
    def post(*args, **kwargs):
        calls.append(kwargs)
        raise ClientError(f'AgentBus returned HTTP {status}.', status=status)
    ns = _text_bound_command('send', 'hello')
    with pytest.raises(ClientError, match='Inspect validation, authorization and destination') as failed:
        send_command(ns, values, lambda *_: (profile, info), lambda value: value, post)
    assert failed.value.status == status
    assert 'acceptance may be uncertain' not in str(failed.value)
    assert 'does not establish custody' in str(failed.value)
    assert 'private-session' not in str(failed.value)
    stages = list((tmp_path / 'send-requests').glob('*.json'))
    assert len(stages) == 1
    retained = json.loads(stages[0].read_text())
    assert retained['request_id'] == calls[0]['delivery_key']
    assert retained['epoch'] == 'a' * 64
    assert retained['request_id'] in str(failed.value)


def test_missing_explicit_stage_explains_first_send_without_submission(tmp_path):
    from src.agentbus_delivery_client import send_command

    values, profile, info = _text_bound_context(tmp_path)
    ns = _text_bound_command('send', 'hello')
    ns.message_id = '7d76697d-ed3f-4abf-afc9-45e20312f42a'
    calls = []
    with pytest.raises(ClientError, match='omit --message-id for a new first send'):
        send_command(ns, values, lambda *_: (profile, info), lambda value: value,
                     lambda *args, **kwargs: calls.append((args, kwargs)))
    assert calls == []
    assert list((tmp_path / 'send-requests').glob('*.json')) == []


@pytest.mark.parametrize('path,code,expected', [
    ('/v1/sessions', 'enrollment_request_expired', 'enrollment_request_expired'),
    ('/v1/sessions', 'private-untrusted-value', None),
    ('/v1/messages', 'enrollment_request_expired', None),
])
def test_transport_enrollment_recovery_header_is_allowlisted(monkeypatch, path, code, expected):
    import io
    from urllib.error import HTTPError

    from src import agentbus_transport_client as transport
    class Opener:
        def open(self, *_args, **_kwargs):
            raise HTTPError('http://localhost', 403, 'denied',
                            {'X-AgentBus-Recovery-Code': code}, io.BytesIO(b'private-response-body'))
    monkeypatch.setattr(transport, 'build_opener', lambda *_: Opener())
    with pytest.raises(ClientError) as failed:
        transport.api({'AGENTBUS_URL': 'http://localhost', 'AGENTBUS_API_TOKEN': 'private-bearer'},
                      path, {'approval_request_id': 'request-one'})
    assert failed.value.recovery_code == expected
    assert 'private-' not in str(failed.value)


def test_successful_durable_send_returns_original_uuid_receipt_without_mutating_provider_result():
    from src.agentbus_delivery_client import send_command
    values = {'_AGENTBUS_DELIVERY_VERSION': '1'}
    profile = {'inbox_id': 'inbox-one', 'repo': 'agentbus',
               'participation': {'session_secret': 'private-session'}}
    calls = []
    response = {'cursor': 7, 'sender': 'local:agentbus:flower'}
    def post(_values, _path, _payload, **kwargs):
        calls.append(kwargs)
        return response
    ns = parse_args(['send', '--identity', 'local:agentbus:flower', '--recipient', 'local:agentbus:other', 'hello'])
    result = send_command(ns, values, lambda *_: (profile, {}), lambda value: value, post)
    receipt = result['delivery_receipt']
    assert {k:v for k,v in receipt.items() if k != 'status'} == {'request_id': calls[0]['delivery_key'], 'state': 'accepted',
                       'provider_delivery': 'not_inferred', 'recipient_execution': 'not_inferred'}
    assert str(UUID(receipt['request_id'])) == receipt['request_id']
    assert 'delivery_receipt' not in response and 'private-session' not in str(result)


@pytest.mark.parametrize('path,status,code,expected', [
    ('/v1/messages',503,'federation_custody_capacity',True),
    ('/v1/federation/messages',503,'federation_custody_capacity',True),
    ('/v1/messages',403,'federation_custody_capacity',False),
    ('/v1/sessions',503,'federation_custody_capacity',False),
    ('/v1/messages',503,'private-untrusted-code',False),
])
def test_transport_capacity_diagnostic_is_fixed_and_path_scoped(monkeypatch,path,status,code,expected):
    import io
    from urllib.error import HTTPError

    from src import agentbus_transport_client as transport
    class Opener:
        def open(self,*_args,**_kwargs):
            raise HTTPError('http://localhost',status,'blocked',
                {'X-AgentBus-Recovery-Code':code,'Retry-After':'60'},io.BytesIO(b'private-response-body'))
    monkeypatch.setattr(transport,'build_opener',lambda *_:Opener())
    with pytest.raises(ClientError) as failed:
        transport.api({'AGENTBUS_URL':'http://localhost','AGENTBUS_API_TOKEN':'private-bearer'},path,{})
    assert (failed.value.recovery_code=='federation_custody_capacity') is expected
    assert ('custody row limit' in str(failed.value)) is expected
    assert 'private-' not in str(failed.value)


@pytest.mark.parametrize("selectors", [
    ["--to", "all"],
    ["--recipient", "all", "--informational"],
    ["--to", "agentbus:other", "--broadcast"],
    ["--broadcast", "--informational"],
    [],
])
def test_invalid_audience_fails_before_profile_network_or_request_staging(monkeypatch, selectors):
    from src import agentbus_delivery_client as delivery

    def forbidden(*args, **kwargs):
        pytest.fail("Invalid audience must fail before profile lookup, UUID allocation or API access")

    monkeypatch.setattr(delivery, "uuid4", forbidden)
    monkeypatch.setattr(delivery, "deliver_payload", forbidden)
    ns = parse_args(["send", "--identity", "agentbus:flower", *selectors, "hello"])
    with pytest.raises(ClientError, match="broadcast|RECIPIENT"):
        delivery.send_command(ns, {}, forbidden, forbidden, forbidden)


def test_same_scope_rename_retry_uses_original_staged_sender_epoch_and_fingerprint(tmp_path):
    import hashlib
    import json
    from copy import deepcopy

    from src.agentbus_delivery_client import send_command
    values={'_AGENTBUS_DELIVERY_VERSION':'2','AGENTBUS_STATE_DIR':str(tmp_path),'AGENTBUS_URL':'http://localhost:8766'}
    profile={'identity':'local:demo:old','repo':'demo','inbox_id':'inbox','channel':'C111','chat_id':'chat',
             'service_url':values['AGENTBUS_URL'],'participation':{'session_id':'session','session_secret':'private'}}
    info={'features':['message-lifecycle-v1'],'lifecycle':{'version':1,'request_epoch':'a'*64}}
    calls=[]
    def post(_values,path,payload,**kwargs):
        calls.append((deepcopy(payload),deepcopy(kwargs)))
        raise ClientError('lost response')
    first=parse_args(['send','--identity',profile['identity'],'--to','local:demo:other','same work'])
    with pytest.raises(ClientError):
        send_command(first,values,lambda *_:(profile,info),lambda x:x,post)
    stage=next((tmp_path/'send-requests').glob('*.json'))
    original=stage.read_bytes()
    key=calls[0][1]['delivery_key']
    profile['identity']='local:demo:renamed'
    info['lifecycle']['request_epoch']='b'*64
    retry=parse_args(['send','--identity',profile['identity'],'--to','local:demo:other','--message-id',key,'same work'])
    with pytest.raises(ClientError):
        send_command(retry,values,lambda *_:(profile,info),lambda x:x,post)
    assert calls[1]==calls[0] and calls[1][0]['sender']=='local:demo:old'
    assert stage.read_bytes()==original
    retained=json.loads(original)
    assert retained['fingerprint']==hashlib.sha256(json.dumps(retained['payload'],sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()).hexdigest()
    retry.text='changed work'
    with pytest.raises(ClientError,match='evidence retained'):
        send_command(retry,values,lambda *_:(profile,info),lambda x:x,post)
    assert len(calls)==2 and stage.read_bytes()==original


def test_request_stage_special_file_is_rejected_without_blocking_or_replacing_it(tmp_path):
    import hashlib
    import json
    import os

    from src.agentbus_lifecycle_client import request_stage
    from src.agentbus_scope_client import scope
    values={'AGENTBUS_STATE_DIR':str(tmp_path),'AGENTBUS_URL':'http://localhost:8766'}
    profile={'identity':'local:demo:a','repo':'demo','service_url':values['AGENTBUS_URL'],'inbox_id':'inbox',
             'channel':'C111','chat_id':'chat','participation':{'session_id':'session'}}
    directory=tmp_path/'send-requests'
    directory.mkdir(mode=0o700)
    name=hashlib.sha256(json.dumps([scope(profile),'retained-key'],sort_keys=True).encode()).hexdigest()+'.json'
    fifo=directory/name
    os.mkfifo(fifo,0o600)
    descriptor=os.open(fifo,os.O_RDWR|os.O_NONBLOCK)
    try:
        with pytest.raises(ClientError,match='not private|invalid'):
            request_stage(values,profile,'retained-key',{},'a'*64,existing=True)
        assert fifo.exists()
    finally:
        os.close(descriptor)


@pytest.mark.parametrize('command,args', [('send',['--recipient','local:agentbus:other']),('reply',['--to-cursor','1'])])
def test_send_and_reply_receipt_locator_keeps_original_uuid_and_bound_identity(command,args):
    from src.agentbus_delivery_client import send_command
    profile = {'identity':'local:agentbus:flower','inbox_id':'inbox-one','repo':'agentbus',
               'participation':{'session_secret':'private-session'}}
    calls=[]
    def post(_values,_path,_payload,**kwargs):
        calls.append(kwargs)
        return {'cursor':7}
    ns=parse_args([command,'--identity',profile['identity'],*args,'hello'])
    receipt=send_command(ns,{'_AGENTBUS_DELIVERY_VERSION':'1'},lambda *_:(profile,{}),lambda v:v,post)['delivery_receipt']
    assert receipt['status']=={'command':'message-status','identity':profile['identity'],
                              'message_id':calls[0]['delivery_key'],'scope':'same_session'}
    assert 'private-session' not in str(receipt)


def test_retry_status_locator_uses_current_profile_without_rewriting_original_sender():
    from src.agentbus_delivery_client import deliver_payload
    profile={"identity":"local:agentbus:renamed","inbox_id":"inbox-one","participation":{"session_secret":"private-session"}}
    payload={"sender":"local:agentbus:original","recipient":"local:agentbus:other","text":"original"}
    calls=[]
    def post(_values,_path,body,**kwargs):
        calls.append((body,kwargs))
        return {"cursor":7}
    key="00000000-0000-4000-8000-000000000099"
    receipt=deliver_payload({"_AGENTBUS_DELIVERY_VERSION":"1"},profile,{},payload,post,message_id=key)["delivery_receipt"]
    assert receipt["request_id"]==key and receipt["status"]["identity"]==profile["identity"]
    assert calls[0][0]["sender"]=="local:agentbus:original" and calls[0][1]["delivery_key"]==key


@pytest.mark.parametrize('status,code,body,expected', [
    (409, 'reply_thread_expired', {'reply_to_cursor': 3}, 'attention-only'),
    (409, 'reply_claim_required', {'reply_to_cursor': 3}, 'agentbus claim'),
    (422, 'unsupported_slack_target', {'recipient': 'slack:U123'}, 'Standalone sends'),
    (409, 'reply_thread_expired', {}, None),
    (422, 'reply_thread_expired', {'reply_to_cursor': 3}, None),
    (409, 'private-code', {'reply_to_cursor': 3}, None),
    (422, 'unsupported_slack_target', {'recipient': 'agentbus:other'}, None),
])
def test_reply_diagnostic_is_scoped(monkeypatch, status, code, body, expected):
    import io
    from urllib.error import HTTPError

    from src import agentbus_transport_client as transport
    class Opener:
        def open(self, *_args, **_kwargs):
            raise HTTPError('http://localhost', status, 'blocked', {'X-AgentBus-Recovery-Code': code},
                            io.BytesIO(b'private-response-body'))
    monkeypatch.setattr(transport, 'build_opener', lambda *_: Opener())
    key = '00000000-0000-4000-8000-000000000099'
    with pytest.raises(ClientError) as failed:
        transport.api({'AGENTBUS_URL': 'http://localhost', 'AGENTBUS_API_TOKEN': 'private-bearer',
                       '_AGENTBUS_DELIVERY_VERSION': '1'}, '/v1/messages', body,
                      session_token='private-session', delivery_key=key)
    assert failed.value.recovery_code == (code if expected else None)
    text = str(failed.value)
    if expected:
        assert expected in text
        assert ('agentbus attention' in text) == (code == 'reply_thread_expired')
        assert ('agentbus claim' in text) == (code == 'reply_claim_required')
    assert 'private-' not in text and key in text and 'message-status' in text


def test_claim_conflict_guidance_is_operation_scoped():
    from src.agentbus_transport_client import recovery_guidance
    advice = recovery_guidance('/v1/messages/4/claim', 409)
    assert 'agentbus attention' in advice and 'ownership' in advice and 'fresh routed send' in advice
    assert 'attention' not in recovery_guidance('/v1/messages/4/claim-recovery', 409)
    assert 'attention' not in recovery_guidance('/v1/messages/4/claim', 403)
