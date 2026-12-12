"""Project retained authenticated custody into a protocol-2 local notification."""
from __future__ import annotations

import hashlib
import re
from functools import partial
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.agentbus_service import MessageStore


class InboxProjectionError(RuntimeError):
    """Projection needs owner recovery; no receipt or checkpoint may hide it."""


def project_message(store: MessageStore, channel: str, origin: str, message_id: str,
                    destination: str, payload: str, provider_ts: str | None, carrier: str | None = None) -> None:
    from src.agentbus_service import SendMessage

    message = SendMessage.model_validate_json(payload)
    # Legacy remote ancestry cannot acquire meaning through a local collision.
    message.thread_ts, message.reply_to_cursor = None, None
    _project(store, channel, origin, message_id, destination, payload, provider_ts, message, carrier=carrier)


def project_ordinary(store: MessageStore, channel: str, origin: str, message_id: str,
                     destination: str, payload: str, provider_ts: str | None, carrier: str | None = None) -> None:
    from src.agentbus_federation_ordinary_service import decode_ordinary
    from src.agentbus_service import SendMessage

    ordinary = decode_ordinary(payload)
    message = SendMessage(**ordinary.message)
    _project(store, channel, origin, message_id, destination, payload, provider_ts, message, ordinary.parent, carrier=carrier)


def _project(store: MessageStore, channel: str, origin: str, message_id: str,
             destination: str, payload: str, provider_ts: str | None, message, parent=None, *, carrier=None) -> None:
    if not isinstance(provider_ts, str) or not re.fullmatch(r'[1-9][0-9]{0,15}\.[0-9]{1,9}', provider_ts):
        raise InboxProjectionError('federation projection requires an actual provider timestamp')
    if store.participation.current_route_for(message.recipient) is not None and not store.channels.local_target(channel, message.recipient):
        raise InboxProjectionError('Federation recipient belongs to another channel')
    digest = hashlib.sha256(payload.encode()).hexdigest()
    key = (origin, message_id, destination)
    with store._lock, store._db:
        store.federation._custody_writer()
        from src.agentbus_federation_retirement_service import retired_inbound
        retired = retired_inbound(store._db, *key)
        if retired is not None:
            if retired['payload_hash'] != digest or retired['channel'] != channel:
                raise InboxProjectionError('retired federation scope or payload mismatch')
            return
        custody = store._db.execute('''SELECT payload_hash FROM federated_messages
            WHERE origin_instance_id=? AND origin_message_id=? AND destination_instance_id=?''', key).fetchone()
        if custody is None or custody['payload_hash'] != digest:
            raise InboxProjectionError('federation projection requires matching authenticated custody')
        occupied = store.message_by_ts(channel, provider_ts)
        raw_carrier = (occupied is not None and carrier is not None
                       and occupied.sender_assurance == 'legacy' and occupied.audience == 'unrouted'
                       and occupied.sender.startswith('slack:') and occupied.text == carrier)
        existing = store._db.execute('''SELECT cursor, payload_hash FROM federation_inbox_projection
            WHERE origin_instance_id=? AND origin_message_id=? AND destination_instance_id=?''', key).fetchone()
        if existing is not None:
            if existing['payload_hash'] != digest or store.message(channel, existing['cursor']) is None:
                raise InboxProjectionError('conflicting federation inbox projection')
            if not raw_carrier:
                _observe_projection(store, channel, existing['cursor'], provider_ts)
            return
        store.federation._custody_capacity('federation_inbox_projection')
        if occupied is not None and not raw_carrier:
            raise InboxProjectionError('federation provider timestamp already belongs to a local message')
        if parent is not None:
            from src.agentbus_federation_ordinary_service import incoming_parent
            message.reply_to_cursor, message.thread_ts = incoming_parent(store, channel, origin, destination, parent, message)
        # The raw carrier retains its timestamp. The notification has no
        # fabricated provider observation and cannot claim raw-row authority.
        reference = provider_ts
        if raw_carrier:
            if parent is None:
                # Reply through the actual retained carrier, without claiming its
                # timestamp as this notification's provider observation.
                message.thread_ts = provider_ts
            from src.agentbus_federation_wire_service import canonical
            from src.agentbus_local_delivery_service import LOCAL_REFERENCE_PREFIX
            reference = LOCAL_REFERENCE_PREFIX + 'federation-' + hashlib.sha256(
                canonical([channel, *key]).encode()).hexdigest()
            if store._db.execute('SELECT 1 FROM messages WHERE channel=? AND slack_ts=?',
                                 (channel, reference)).fetchone() is not None:
                raise InboxProjectionError('unmapped local federation notification already exists')
        projected = store._append(channel, reference, message)
        store._db.execute('''INSERT INTO federation_inbox_projection
            (origin_instance_id, origin_message_id, destination_instance_id, cursor, payload_hash)
            VALUES (?, ?, ?, ?, ?)''', (*key, projected.cursor, digest))
        # Capture the actual recipient population at first authenticated ingress,
        # even while peer negotiation is pending. Never reconstruct it later.
        # This grants neither human/session provenance nor automatic host execution.
        store.lifecycle.register(channel, projected.cursor, message, federation_authenticated=True)
        if not raw_carrier:
            _observe_projection(store, channel, projected.cursor, provider_ts)


def _observe_projection(store: MessageStore, channel: str, cursor: int, reference: str) -> None:
    try:
        store.local_delivery._observe_cursor(channel, cursor, reference)
    except ValueError as exc:
        raise InboxProjectionError('projection observation could not commit') from exc


def bind_ordinary_delivery(bridge, store: MessageStore, channel: str) -> bool:
    """Keep provider references in their actual channel; legacy bindings stay absent."""
    from src.agentbus_federation_ordinary_service import submission_thread

    bridge.project_submission, bridge.ordinary_channel, bridge.submission_thread = None, None, None
    if getattr(bridge, 'channel', channel) != channel:
        return False
    bridge.project_submission = partial(store.local_delivery.observe_federated, channel)
    bridge.ordinary_channel = channel
    bridge.submission_thread = partial(submission_thread, store, channel)
    bridge.enqueue_settlements = partial(enqueue_settlements, bridge, store, channel)
    setattr(store, 'federation_settlement_on_ack', bridge.enqueue_settlements)
    setattr(store, 'federation_settlement_channel', channel)
    return True


def enqueue_settlements(bridge, store: MessageStore, channel: str, *, cursors=None) -> None:
    """Existing worker scans bounded retained projections; only semantic ACK settles."""
    import json

    from src.agentbus_federation_wire_service import canonical, encode_frame

    if not store.lifecycle.enabled or not any(bridge.settlement_supported(origin) for origin in bridge.bindings):
        return
    marker = 'federation_settlement_scan_v1:' + channel
    with store._lock:
        db = store._db
        row = db.execute('SELECT value FROM metadata WHERE key=?', (marker,)).fetchone()
        after = int(row[0]) if row else 0
        if cursors is None:
            rows = db.execute('''SELECT f.* FROM federation_inbox_projection f
                JOIN messages m ON m.cursor=f.cursor WHERE m.channel=? AND f.cursor>?
                ORDER BY f.cursor LIMIT 100''', (channel, after)).fetchall()
        else:
            if not 1 <= len(cursors) <= 200 or any(type(cursor) is not int or cursor < 1 for cursor in cursors):
                raise ValueError('Settlement selection requires 1..200 retained internal positions')
            slots = ','.join('?' for _ in cursors)
            rows = db.execute(f'''SELECT f.* FROM federation_inbox_projection f
                JOIN messages m ON m.cursor=f.cursor WHERE m.channel=? AND f.cursor IN ({slots})
                ORDER BY f.cursor LIMIT 200''', (channel, *cursors)).fetchall()
        for item in rows:
            peer = bridge.bindings.get(item['origin_instance_id'])
            if peer is None or not bridge.settlement_supported(peer.instance_id) or item['destination_instance_id'] != bridge.identity.instance_id:
                continue
            targets = db.execute('''SELECT count(*),sum(CASE WHEN state='handled' AND semantic_ack_at IS NOT NULL
                THEN 1 ELSE 0 END) FROM lifecycle_targets WHERE cursor=? AND channel=?''',
                (item['cursor'], channel)).fetchone()
            if not targets[0] or targets[0] != targets[1]:
                continue
            evidence = canonical({'origin': item['origin_instance_id'], 'message': item['origin_message_id'],
                'destination': item['destination_instance_id'], 'payload_hash': item['payload_hash'],
                'disposition': 'all_retained_targets_semantically_acknowledged'})
            key = 'settlement-' + hashlib.sha256(evidence.encode()).hexdigest()
            retained = bridge.store.obligation(bridge.identity.instance_id, key, peer.instance_id)
            if retained is not None:
                if retained['kind'] != 'settlement' or json.loads(retained['payload']).get('payload') != evidence:
                    raise InboxProjectionError('Retained settlement conflicts with recipient evidence')
                continue
            frame = encode_frame(bridge.identity, 'settlement', key, peer.instance_id, evidence, version=5)
            bridge.store.accept(origin_instance_id=bridge.identity.instance_id, origin_message_id=key,
                                destination_instance_id=peer.instance_id, payload=frame, kind='settlement')
        position = rows[-1]['cursor'] if len(rows) == 100 else 0
        if cursors is None and position != after:
            with db:
                db.execute('INSERT OR REPLACE INTO metadata(key,value) VALUES(?,?)', (marker, json.dumps(position)))
