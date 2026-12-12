"""Bounded compaction of settled outbound custody, with durable replay pins."""
from __future__ import annotations

import hashlib
import json
import time
import zlib
from datetime import datetime, timezone

MAX_ROWS = 65536
MAX_BYTES = 512 * 1024 * 1024
MIN_AGE = 14 * 86400


class ArchiveIntegrityError(RuntimeError):
    """Retained custody failed integrity; never classify this as untrusted ingress."""


def protect_custody_version(db):
    """Prevent the prior lifecycle writer from reopening newly accepted custody."""
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='metadata'").fetchone():
        db.execute("UPDATE metadata SET value='3' WHERE key='message_lifecycle_version' AND value IN ('1','2')")


def settled_record(record):
    """Protocol custody settlement is distinct from an agent semantic ACK."""
    kind, state = record['kind'], record['state']
    if kind == 'message':
        return state == 'acknowledged'
    if kind in {'directory', 'settlement', 'operator_request', 'operator_result'}:
        return state == 'destination_accepted'
    if kind in {'receipt', 'capability'}:
        requested = record['recovery_requested'] if 'recovery_requested' in record.keys() else 0
        return state == 'submitted' and bool(record['provider_ref']) and not requested
    return False


def initialize_archive(db):
    db.execute('''CREATE TABLE IF NOT EXISTS federation_retired_obligations (
        origin_instance_id TEXT NOT NULL, origin_message_id TEXT NOT NULL,
        destination_instance_id TEXT NOT NULL, payload_hash TEXT NOT NULL,
        origin_payload_hash TEXT NOT NULL, record_json TEXT NOT NULL,
        payload BLOB NOT NULL, original_bytes INTEGER NOT NULL, retired_at REAL NOT NULL,
        PRIMARY KEY(origin_instance_id,origin_message_id,destination_instance_id))''')
    db.execute('CREATE INDEX IF NOT EXISTS federation_retired_request_hash '
               'ON federation_retired_obligations(origin_message_id,payload_hash)')
    db.execute('''CREATE TABLE IF NOT EXISTS federation_retired_inbound (
        origin_instance_id TEXT NOT NULL, origin_message_id TEXT NOT NULL,
        destination_instance_id TEXT NOT NULL, payload_hash TEXT NOT NULL,
        payload BLOB NOT NULL, original_bytes INTEGER NOT NULL, cursor INTEGER UNIQUE,
        channel TEXT NOT NULL, received_at TEXT NOT NULL, retired_at REAL NOT NULL, kind TEXT NOT NULL,
        PRIMARY KEY(origin_instance_id,origin_message_id,destination_instance_id))''')


def decode_archive_payload(row):
    if not 1 <= row['original_bytes'] <= 48000 or len(row['payload']) > 48100:
        raise ValueError('Invalid archive payload bound')
    inflater = zlib.decompressobj()
    raw = inflater.decompress(row['payload'], 48001)
    if (len(raw) != row['original_bytes'] or not inflater.eof or inflater.unused_data
            or inflater.unconsumed_tail or hashlib.sha256(raw).hexdigest() != row['payload_hash']):
        raise ValueError('Invalid archive payload digest')
    return raw.decode('utf-8')


def retired_inbound(db, origin, message, destination):
    row = db.execute('SELECT * FROM federation_retired_inbound WHERE origin_instance_id=? '
                     'AND origin_message_id=? AND destination_instance_id=?', (origin, message, destination)).fetchone()
    if row is None:
        return None
    try:
        return {**dict(row), 'payload': decode_archive_payload(row), 'retired': True}
    except (ValueError, TypeError, zlib.error):
        raise ArchiveIntegrityError('Inbound federation archive integrity requires operator recovery') from None


def retired_obligation(db, origin, message, destination):
    row = db.execute('SELECT * FROM federation_retired_obligations WHERE origin_instance_id=? '
                     'AND origin_message_id=? AND destination_instance_id=?',
                     (origin, message, destination)).fetchone()
    if row is None:
        return None
    try:
        payload = decode_archive_payload(row)
        if len(row['record_json'].encode()) > 8192:
            raise ValueError()
        record = json.loads(row['record_json'])
        if ((record['origin_instance_id'], record['origin_message_id'], record['destination_instance_id'])
                != (origin, message, destination) or not settled_record(record)
                or record['payload_hash'] != row['payload_hash']):
            raise ValueError()
        return {**record, 'payload': payload, 'retired': True,
                'origin_payload_hash': row['origin_payload_hash']}
    except (ValueError, KeyError, TypeError, RecursionError, zlib.error):
        raise ArchiveIntegrityError('Federation archive integrity requires operator recovery') from None


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


class FederationRetirement:
    """Caller owns the store lock or exclusive offline database lease."""

    def __init__(self, db):
        self.db = db

    def _scope(self):
        row = self.db.execute("SELECT value FROM metadata WHERE key='inbox_id'").fetchone()
        if row is None:
            raise ValueError('Known database scope required')
        return row[0]

    def preview(self, *, now=None, scan_after=None, inbound_after=0):
        instant = time.time() if now is None else now
        if type(instant) not in (int, float) or not 0 < instant <= time.time() + 1:
            raise ValueError('Preview clock is invalid or ahead of the current clock')
        if scan_after is not None and (not isinstance(scan_after, (list, tuple)) or len(scan_after) != 3
                or any(not isinstance(value, str) or len(value) > 256 for value in scan_after)):
            raise ValueError('Invalid compaction scan checkpoint')
        if type(inbound_after) is not int or inbound_after < 0:
            raise ValueError('Invalid inbound compaction scan checkpoint')
        rows = self.db.execute('SELECT origin_instance_id,origin_message_id,destination_instance_id,'
            'state,kind,payload_hash,updated_at,provider_ref,recovery_requested FROM bridge_obligations WHERE '
            '(origin_instance_id,origin_message_id,destination_instance_id) > (?,?,?) '
            'ORDER BY origin_instance_id,origin_message_id,destination_instance_id LIMIT 1001',
            tuple(scan_after) if scan_after is not None else ('', '', '')).fetchall()
        eligible: list[dict] = []
        outbound_limit = 50 if self.db.execute('SELECT 1 FROM federation_inbox_projection LIMIT 1').fetchone() else 100
        pinned = {'unsettled': 0, 'recent_or_unknown': 0, 'reference': 0, 'unsupported_kind': 0}
        for row in rows[:1000]:
            if not settled_record(row):
                pinned['unsettled'] += 1
                continue
            try:
                updated = datetime.fromisoformat(row['updated_at'])
                if updated.tzinfo is None or instant - updated.timestamp() < MIN_AGE:
                    raise ValueError()
            except (ValueError, TypeError, OverflowError):
                pinned['recent_or_unknown'] += 1
                continue
            local = self.db.execute('SELECT state,federation_frame_hash FROM local_delivery_obligations '
                                   'WHERE request_id=? LIMIT 17', (row['origin_message_id'],)).fetchall()
            if local and (len(local) > 16 or any(ref['state'] != 'submitted'
                    or ref['federation_frame_hash'] != row['payload_hash'] for ref in local)):
                pinned['reference'] += 1
                continue
            if len(eligible) < outbound_limit:
                eligible.append({key: row[key] for key in (
                    'origin_instance_id', 'origin_message_id', 'destination_instance_id',
                    'state', 'payload_hash', 'updated_at', 'kind')})
                if len(eligible) == outbound_limit:
                    rows = rows[:rows.index(row) + 1]
                    break
        inbound, inbound_next, inbound_pins, inbound_partial = self._preview_inbound(instant, inbound_after, 100 - len(eligible))
        inbound.extend(self._preview_operator(instant, 100 - len(eligible) - len(inbound)))
        pinned.update(inbound_pins)
        result = {'version': 2, 'scope': self._scope(), 'as_of': instant,
                  'eligible': eligible, 'pinned': pinned,
                  'inbound_eligible': inbound, 'inbound_scan_after': inbound_after, 'inbound_scan_next': inbound_next,
                  'partial': len(rows) > 1000 or len(eligible) == outbound_limit or inbound_partial,
                  'scan_after': list(scan_after) if scan_after is not None else None,
                  'scan_next': [rows[min(len(rows), 1000)-1][key] for key in
                      ('origin_instance_id', 'origin_message_id', 'destination_instance_id')] if rows else None}
        return {**result, 'digest': _digest(result)}

    def _preview_inbound(self, instant, after, available):
        pinned = {'inbound_unsettled': 0, 'inbound_recent_or_unknown': 0}
        if available == 0:
            return [], after, pinned, False
        rows = self.db.execute('''SELECT f.origin_instance_id,f.origin_message_id,f.destination_instance_id,
            f.payload_hash,f.received_at,f.kind,p.cursor,m.channel FROM federated_messages f
            JOIN federation_inbox_projection p USING(origin_instance_id,origin_message_id,destination_instance_id)
            JOIN messages m ON m.cursor=p.cursor WHERE p.cursor>? ORDER BY p.cursor LIMIT 1000''', (after,)).fetchall()
        selected, last = [], 0
        for row in rows:
            last = row['cursor']
            targets = self.db.execute('''SELECT count(*),sum(CASE WHEN state='handled' AND semantic_ack_at IS NOT NULL
                THEN 1 ELSE 0 END),max(semantic_ack_at) FROM lifecycle_targets WHERE channel=? AND cursor=?''',
                (row['channel'], row['cursor'])).fetchone()
            if not targets[0] or targets[0] != targets[1]:
                pinned['inbound_unsettled'] += 1
                continue
            evidence = json.dumps({'origin': row['origin_instance_id'], 'message': row['origin_message_id'],
                'destination': row['destination_instance_id'], 'payload_hash': row['payload_hash'],
                'disposition': 'all_retained_targets_semantically_acknowledged'}, sort_keys=True, separators=(',', ':'))
            key = 'settlement-' + hashlib.sha256(evidence.encode()).hexdigest()
            receipt = self.db.execute("SELECT * FROM bridge_obligations WHERE origin_instance_id=? "
                "AND origin_message_id=? AND destination_instance_id=? AND kind='settlement'",
                (row['destination_instance_id'], key, row['origin_instance_id'])).fetchone()
            if receipt is None:
                receipt = retired_obligation(self.db, row['destination_instance_id'], key, row['origin_instance_id'])
            if receipt is None or receipt['state'] != 'destination_accepted':
                pinned['inbound_unsettled'] += 1
                continue
            frame = json.loads(receipt['payload'])
            if (hashlib.sha256(receipt['payload'].encode()).hexdigest() != receipt['payload_hash']
                    or frame.get('kind') != 'settlement' or frame.get('payload') != evidence
                    or frame.get('origin_instance_id') != row['destination_instance_id']
                    or frame.get('destination_instance_id') != row['origin_instance_id']):
                raise ValueError('Inbound retirement settlement evidence requires operator recovery')
            try:
                observed = [datetime.fromisoformat(row['received_at']), datetime.fromisoformat(receipt['updated_at'])]
                if any(value.tzinfo is None for value in observed) or instant - max(
                        targets[2], *(value.timestamp() for value in observed)) < MIN_AGE:
                    raise ValueError()
            except (ValueError, TypeError, OverflowError):
                pinned['inbound_recent_or_unknown'] += 1
                continue
            selected.append(dict(row))
            if len(selected) == available:
                break
        return selected, last, pinned, len(rows) == 1000 or len(selected) == available

    def _preview_operator(self, instant, available):
        if available == 0 or self.db.execute("SELECT 1 FROM sqlite_master WHERE name='operator_remote_requests'").fetchone() is None:
            return []
        cutoff = datetime.fromtimestamp(instant - MIN_AGE, timezone.utc).isoformat()
        rows = self.db.execute("SELECT * FROM federated_messages WHERE kind IN ('operator_request','operator_result') "
            'AND received_at<=? ORDER BY kind,received_at LIMIT ?', (cutoff, available)).fetchall()
        selected = []
        for row in rows:
            body = json.loads(row['payload'])
            if row['kind'] == 'operator_request':
                proof = self.db.execute('SELECT payload FROM operator_remote_requests WHERE origin=? AND request_id=?',
                    (row['origin_instance_id'], body.get('request_id'))).fetchone()
                channel = body.get('channel')
                valid = proof is not None and proof['payload'] == row['payload']
            else:
                proof = self.db.execute('SELECT t.request_hash,t.revision,f.channel FROM operator_fanout_targets t '
                    'JOIN operator_fanout f USING(request_id) WHERE t.origin=? AND t.request_id=?',
                    (row['origin_instance_id'], body.get('request_id'))).fetchone()
                channel = proof['channel'] if proof is not None else None
                valid = (proof is not None and proof['request_hash'] == body.get('request_hash')
                         and type(body.get('revision')) is int and proof['revision'] >= body['revision'])
            if valid and isinstance(channel, str):
                selected.append({key: row[key] for key in ('origin_instance_id', 'origin_message_id',
                    'destination_instance_id', 'payload_hash', 'received_at', 'kind')} | {'cursor': None, 'channel': channel})
        return selected

    def apply(self, plan):
        if (not isinstance(plan, dict) or len(json.dumps(plan).encode()) > 262144
                or set(plan) != {'version', 'scope', 'as_of', 'eligible', 'pinned', 'partial', 'digest', 'scan_after', 'scan_next',
                                 'inbound_eligible', 'inbound_scan_after', 'inbound_scan_next'}
                or plan.get('version') != 2 or plan['digest'] != _digest({k:v for k,v in plan.items() if k != 'digest'})):
            raise ValueError('Exact retirement preview digest required')
        if plan['scope'] != self._scope():
            raise ValueError('Retirement preview database scope differs')
        if self.db.in_transaction:
            raise ValueError('Custody compaction requires its own transaction')
        try:
            self.db.execute('BEGIN IMMEDIATE')
            if self.preview(now=plan['as_of'], scan_after=plan['scan_after'], inbound_after=plan['inbound_scan_after']) != plan:
                raise ValueError('Retirement preview changed; inspect a fresh preview')
            initialize_archive(self.db)
            count, used = self.db.execute('SELECT count(*),coalesce(sum(length(payload)),0) '
                                          'FROM federation_retired_obligations').fetchone()
            inbound_count, inbound_used = self.db.execute('SELECT count(*),coalesce(sum(length(payload)),0) '
                                                         'FROM federation_retired_inbound').fetchone()
            count, used = count + inbound_count, used + inbound_used
            for item in plan['eligible']:
                key = tuple(item[k] for k in ('origin_instance_id', 'origin_message_id', 'destination_instance_id'))
                row = self.db.execute('SELECT * FROM bridge_obligations WHERE origin_instance_id=? '
                    'AND origin_message_id=? AND destination_instance_id=?', key).fetchone()
                origin = self.db.execute('SELECT payload_hash FROM federation_origin_messages '
                    'WHERE origin_instance_id=? AND origin_message_id=?', key[:2]).fetchone()
                if row is None or origin is None:
                    raise ValueError('Retirement preview lost original custody')
                raw = row['payload'].encode()
                if not 1 <= len(raw) <= 48000 or hashlib.sha256(raw).hexdigest() != row['payload_hash']:
                    raise ValueError('Original custody hash mismatch')
                compressed = zlib.compress(raw)
                count += 1
                used += len(compressed)
                if count > MAX_ROWS or used > MAX_BYTES:
                    raise ValueError('Retirement archive capacity exhausted; custody retained')
                record = {k:row[k] for k in row.keys() if k != 'payload'}
                record_json = json.dumps(record, sort_keys=True)
                if len(record_json.encode()) > 8192:
                    raise ValueError('Retirement archive metadata bound exceeded; custody retained')
                self.db.execute('INSERT INTO federation_retired_obligations VALUES(?,?,?,?,?,?,?,?,?)',
                    (*key, row['payload_hash'], origin['payload_hash'], record_json,
                     compressed, len(raw), time.time()))
                self.db.execute('DELETE FROM bridge_obligations WHERE origin_instance_id=? '
                    'AND origin_message_id=? AND destination_instance_id=?', key)
                if self.db.execute('SELECT 1 FROM bridge_obligations WHERE origin_instance_id=? '
                                   'AND origin_message_id=? LIMIT 1', key[:2]).fetchone() is None:
                    self.db.execute('DELETE FROM federation_origin_messages WHERE origin_instance_id=? '
                                    'AND origin_message_id=?', key[:2])
            for item in plan['inbound_eligible']:
                key = tuple(item[k] for k in ('origin_instance_id', 'origin_message_id', 'destination_instance_id'))
                row = self.db.execute('SELECT * FROM federated_messages WHERE origin_instance_id=? '
                    'AND origin_message_id=? AND destination_instance_id=?', key).fetchone()
                raw = row['payload'].encode()
                if not 1 <= len(raw) <= 48000 or hashlib.sha256(raw).hexdigest() != item['payload_hash']:
                    raise ValueError('Inbound custody hash mismatch')
                compressed = zlib.compress(raw)
                count, used = count + 1, used + len(compressed)
                if count > MAX_ROWS or used > MAX_BYTES:
                    raise ValueError('Retirement archive capacity exhausted; inbound custody retained')
                self.db.execute('INSERT INTO federation_retired_inbound VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                    (*key, item['payload_hash'], compressed, len(raw), item['cursor'], item['channel'],
                     item['received_at'], time.time(), item['kind']))
                self.db.execute('DELETE FROM federation_inbox_projection WHERE origin_instance_id=? '
                    'AND origin_message_id=? AND destination_instance_id=?', key)
                self.db.execute('DELETE FROM federated_messages WHERE origin_instance_id=? '
                    'AND origin_message_id=? AND destination_instance_id=?', key)
            if plan['inbound_eligible'] or any(item['kind'] != 'message' for item in plan['eligible']):
                protect_custody_version(self.db)
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise
        return {'archived': len(plan['eligible']) + len(plan['inbound_eligible']), 'digest': plan['digest'],
                'inbound_archived': len(plan['inbound_eligible']), 'semantic_acknowledgement_inferred': False}


class AutomaticFederationCompaction:
    """Opt-in hourly maintenance using the existing delivery tick and store lock."""

    def __init__(self, owner, *, now=time.time):
        self.owner, self.now = owner, now
        self.next_at = 0.0

    def tick(self):
        instant = self.now()
        if instant < self.next_at:
            return None
        self.next_at = instant + 3600
        with self.owner._lock:
            db = self.owner._db
            row = db.execute("SELECT value FROM metadata WHERE key='federation_compaction_latest_v1'").fetchone()
            previous = json.loads(row[0]) if row else {}
            if not isinstance(previous, dict) or (previous and (
                    type(previous.get('observed_at')) not in (int, float)
                    or not 0 < previous['observed_at'] <= instant)):
                raise ValueError('Compaction checkpoint requires operator recovery')
            if previous and instant - previous['observed_at'] < 3600:
                return None
            owner = FederationRetirement(db)
            plan = owner.preview(now=instant, scan_after=previous.get('scan_next'),
                                 inbound_after=previous.get('inbound_scan_next', 0))
            report = owner.apply(plan) if plan['eligible'] or plan['inbound_eligible'] else {'archived': 0}
            report.update({'observed_at': instant, 'scan_next': plan['scan_next'],
                           'pinned': plan['pinned'], 'minimum_age_seconds': MIN_AGE,
                           'eligible_sample': len(plan['eligible']) + len(plan['inbound_eligible']), 'partial': plan['partial'],
                           'inbound_scan_next': plan['inbound_scan_next']})
            with db:
                db.execute("INSERT OR REPLACE INTO metadata(key,value) VALUES(?,?)",
                           ('federation_compaction_latest_v1', json.dumps(report, sort_keys=True)))
            return report
