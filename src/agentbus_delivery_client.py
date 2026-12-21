"""Negotiate ordinary send custody without changing protocol-2 payloads."""
from __future__ import annotations

import sys
from uuid import UUID, uuid4

from src.agentbus_transport_client import ClientError, profile_session_token

# Protocol-2 text bound; characters, not UTF-8 bytes. Keep service parity tested.
MAX_TEXT_CHARACTERS = 6000


def send_command(ns, values, checked_profile, resolve_identity, api):
    send_profile: dict | None = None
    if ns.command == "reply":
        identity = resolve_identity(ns.identity)
        profile, info = checked_profile(values, identity)
        text = sys.stdin.read() if ns.text == "-" else ns.text
        payload = {
            "sender": identity, "text": text, "repo": profile["repo"], "kind": "reply",
            "reply_to_cursor": ns.to_cursor,
        }
        send_profile = profile
    elif ns.command == "send":
        if ns.reply_to_cursor is not None:
            raise ClientError("Use `agentbus reply --to-cursor CURSOR` so the service derives reply routing.")
        if bool(ns.identity) == bool(ns.sender):
            raise ClientError("Use exactly one of --identity or --sender.")
        if ns.broadcast and ns.recipient:
            raise ClientError("Use either --to/--recipient or --broadcast.")
        if ns.broadcast and ns.informational:
            raise ClientError("Use either --broadcast or --informational.")
        if not ns.recipient and not ns.broadcast:
            raise ClientError("Every send requires --to RECIPIENT or --broadcast; message kind does not select a destination.")
        if ns.informational and not ns.recipient:
            raise ClientError("Informational messages require --to RECIPIENT.")
        if ns.recipient == "all":
            raise ClientError("Use --broadcast to address all agents in this channel; --to/--recipient requires one identity.")
        sender = resolve_identity(ns.identity or ns.sender)
        send_profile, info = checked_profile(values, sender)
        recipient = ns.recipient or "all"
        audience = "broadcast" if ns.broadcast else "informational" if ns.informational else \
                   "direct" if ns.recipient else None
        payload = {"sender": sender, "recipient": recipient, "text": ns.text, "kind": ns.kind}
        if audience:
            payload["audience"] = audience
        if ns.repo:
            payload["repo"] = ns.repo
        elif send_profile is not None:
            payload["repo"] = send_profile["repo"]
        if ns.correlation_id:
            payload["correlation_id"] = ns.correlation_id
        if ns.thread_ts:
            payload["thread_ts"] = ns.thread_ts
        if payload["text"] == "-":
            payload["text"] = sys.stdin.read()

    if send_profile is None:
        raise ClientError("A joined sender profile is required")
    return deliver_payload(values, send_profile, info, payload, api,
                           message_id=getattr(ns, 'message_id', None),
                           legacy_replay=getattr(ns, 'legacy_replay', False))


def deliver_payload(values, send_profile, info, payload, api, *, message_id=None, legacy_replay=False):
    """Shared send and introduction custody; callers supply literal, already-expanded text."""
    if not 1 <= len(payload["text"]) <= MAX_TEXT_CHARACTERS:
        raise ClientError("Message text must contain 1..6000 characters; no message submitted. "
                          "Split new work before sending; preserve any original retry stage.")
    session = profile_session_token(send_profile)
    explicit = message_id
    if legacy_replay and (explicit is None or values.get('_AGENTBUS_DELIVERY_VERSION') != '2'):
        raise ClientError('Legacy replay requires an original --message-id and an active lifecycle server')
    capable = values.get('_AGENTBUS_DELIVERY_VERSION') in {'1','2'} and session is not None
    if explicit is not None:
        try:
            if str(UUID(explicit)) != explicit:
                raise ValueError()
        except ValueError:
            raise ClientError('--message-id must be a canonical UUID.') from None
        if not capable:
            raise ClientError('Server must advertise durable delivery and the sender must have a joined session.')
    if not capable:
        return api(values, '/v1/messages', payload, session_token=session, inbox_id=send_profile["inbox_id"])
    key = explicit or str(uuid4())
    options = {}
    if values.get('_AGENTBUS_DELIVERY_VERSION') == '2' and not legacy_replay:
        from src.agentbus_lifecycle_client import request_stage
        lifecycle = info.get('lifecycle') or {}
        if 'message-lifecycle-v1' not in info.get('features', []) or lifecycle.get('version') != 1:
            raise ClientError('Server lifecycle capability is incomplete; no message submitted')
        options['delivery_epoch'], payload = request_stage(values, send_profile, key, payload,
            lifecycle.get('request_epoch'), existing=explicit is not None, preserve_sender=True)
    try:
        result = api(values, '/v1/messages', payload, session_token=session, delivery_key=key, inbox_id=send_profile["inbox_id"], **options)
        return {**result, 'delivery_receipt': {'request_id': key, 'state': 'accepted',
                'provider_delivery': 'not_inferred', 'recipient_execution': 'not_inferred',
                'status': {'command': 'message-status', 'identity': send_profile.get('identity', payload['sender']),
                           'message_id': key, 'scope': 'same_session'}}}
    except ClientError as exc:
        if exc.recovery_code in {'reply_thread_expired', 'reply_claim_required', 'unsupported_slack_target'}:
            raise
        if exc.status == 410:
            raise exc.with_context(f'Request expired. Its identity {key} is retained; do not resubmit under a new UUID. {exc}',
                                   request_id=key) from None
        if exc.status in {409, 426}:
            raise exc.with_context(f'{exc} Request identity or capability rejected; preserve the original record.', request_id=key) from None
        if exc.status in {400, 401, 403, 404, 413, 422}:
            raise exc.with_context(
                f'{exc} Inspect validation, authorization and destination before retrying. '
                f'Preserve the original request stage and UUID {key}; this response does not establish custody.',
                request_id=key,
            ) from None
        raise exc.with_context(f'{exc} Inspect the original request with agentbus message-status --message-id {key} '
                               'using the same --identity before any retry; acceptance may be uncertain.',
                               request_id=key) from None
