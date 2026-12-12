"""Acknowledged outbound archival preserves replay identity and blocks unsafe rows."""
import hashlib
import json

import pytest

from src.agentbus_federation_retirement_service import ArchiveIntegrityError, FederationRetirement
from src.agentbus_service import MessageStore


@pytest.fixture
def custody(tmp_path):
    store = MessageStore(tmp_path / 'custody.sqlite3')
    yield store
    store.close()


def settled(store, key='old', state='acknowledged'):
    store.federation.accept(origin_instance_id='home', origin_message_id=key,
        destination_instance_id='peer', payload='{"retained":"wire"}', local_payload='{"retained":"origin"}')
    store._db.execute('UPDATE bridge_obligations SET state=?,updated_at=? WHERE origin_message_id=?',
                      (state, '2020-01-01T00:00:00+00:00', key))
    store._db.commit()


def test_health_reuses_observation_without_scanning_retirement(custody, monkeypatch):
    from src.agentbus_service import Settings
    from src.agentbus_status_api_service import service_dashboard
    def forbidden(*_args, **_kwargs):
        raise AssertionError('Health must not scan retirement eligibility')
    monkeypatch.setattr(FederationRetirement, 'preview', forbidden)
    settings = Settings(api_token='test', slack_bot_token='xoxb-test', slack_app_token='xapp-test',
                        slack_channel='C111', db_path=__import__('pathlib').Path('unused'))
    first = service_dashboard(settings, custody)['federation_compaction']
    assert first['eligible_sample'] is None and first['observed_at'] is None
    observation = {'observed_at':100, 'eligible_sample':3, 'partial':True, 'pinned':{'unsettled':2}}
    custody._db.execute('INSERT OR REPLACE INTO metadata VALUES (?,?)',
                       ('federation_compaction_latest_v1', json.dumps(observation)))
    custody._db.commit()
    before = custody._db.total_changes
    sampled = service_dashboard(settings, custody)['federation_compaction']
    assert sampled['eligible_sample'] == 3 and sampled['observed_at'] == 100
    assert sampled['pinned_sample'] == {'unsettled':2} and sampled['partial']
    assert custody._db.total_changes == before
    custody._db.execute('UPDATE metadata SET value=? WHERE key=?',
        (json.dumps({'observed_at':'private invalid value','pinned':'malformed'}), 'federation_compaction_latest_v1'))
    custody._db.commit()
    invalid = service_dashboard(settings, custody)['federation_compaction']
    assert invalid['eligible_sample'] is None and invalid['observed_at'] is None
    assert invalid['error'] == 'custody_observation_unavailable_no_retirement_authorized'


def test_compaction_integrity_failure_does_not_stop_local_delivery():
    import asyncio
    from types import SimpleNamespace

    from src.agentbus_delivery_runtime_service import run_delivery
    from src.agentbus_worker_status_service import WorkerObservations

    async def check():
        posted = asyncio.Event()
        calls = []
        def broken():
            raise ArchiveIntegrityError('private retained record context')
        async def submit():
            calls.append('local delivery')
            posted.set()
        worker = SimpleNamespace(store=SimpleNamespace(lifecycle=SimpleNamespace(enabled=False)),
            observations=WorkerObservations(), wake=asyncio.Event(), submit_once=submit,
            federation_compaction=SimpleNamespace(tick=broken))
        task = asyncio.create_task(run_delivery(worker))
        try:
            await asyncio.wait_for(posted.wait(), timeout=2)
            assert calls == ['local delivery']
            delivery = worker.observations.snapshot()['delivery']
            assert delivery['state'] == 'degraded' and delivery['error'] == 'federation_compaction_failed'
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
    asyncio.run(check())


def test_archive_frees_active_rows_but_preserves_exact_retry_and_conflict(custody):
    settled(custody)
    owner = FederationRetirement(custody._db)
    before = custody._db.total_changes
    plan = owner.preview(now=1_700_000_000)
    assert custody._db.total_changes == before and len(plan['eligible']) == 1
    result = owner.apply(plan)
    assert result['archived'] == 1
    assert custody.federation.capacity()['rows']['bridge_obligations'] == 0
    retry = custody.federation.accept(origin_instance_id='home', origin_message_id='old',
        destination_instance_id='peer', payload='{"retained":"wire"}', local_payload='{"retained":"origin"}')
    assert retry['state'] == 'acknowledged' and retry['retired'] is True
    assert custody.federation.capacity()['rows']['bridge_obligations'] == 0
    with pytest.raises(ValueError, match='conflicting'):
        custody.federation.accept(origin_instance_id='home', origin_message_id='old',
            destination_instance_id='peer', payload='changed', local_payload='{"retained":"origin"}')


def test_unsettled_recent_and_changed_preview_stay_pinned(custody):
    settled(custody, 'unknown', 'uncertain')
    settled(custody, 'destination', 'destination_accepted')
    settled(custody)
    owner = FederationRetirement(custody._db)
    plan = owner.preview(now=1_700_000_000)
    assert len(plan['eligible']) == 1 and plan['pinned']['unsettled'] == 2
    custody._db.execute("UPDATE bridge_obligations SET updated_at='2026-01-01' WHERE origin_message_id='old'")
    custody._db.commit()
    with pytest.raises(ValueError, match='preview'):
        owner.apply(plan)
    assert custody.federation.capacity()['rows']['bridge_obligations'] == 3


@pytest.mark.parametrize('kind,state,reference,eligible', [
    ('receipt', 'submitted', '1.000001', True),
    ('receipt', 'submitted', None, False),
    ('receipt', 'uncertain', '1.000001', False),
    ('capability', 'submitted', '1.000001', True),
    ('directory', 'destination_accepted', None, True),
    ('directory', 'submitted', '1.000001', False),
    ('operator_request', 'destination_accepted', None, True),
    ('operator_result', 'submitted', '1.000001', False),
    ('settlement', 'destination_accepted', None, True),
    ('message', 'destination_accepted', '1.000001', False),
])
def test_housekeeping_retirement_never_fabricates_recipient_ack(custody, kind, state, reference, eligible):
    custody.federation.accept(origin_instance_id='home', origin_message_id='protocol',
                             destination_instance_id='peer', payload='retained', kind=kind)
    custody._db.execute('UPDATE bridge_obligations SET state=?,provider_ref=?,updated_at=?',
                        (state, reference, '2020-01-01T00:00:00+00:00'))
    custody._db.commit()
    retirement = FederationRetirement(custody._db)
    plan = retirement.preview(now=1_700_000_000)
    assert bool(plan['eligible']) is eligible
    if eligible:
        retirement.apply(plan)
        row = custody.federation.obligation('home', 'protocol', 'peer')
        assert row['retired'] and row['state'] == state


def test_corrupt_archive_never_becomes_absence(custody):
    settled(custody)
    owner = FederationRetirement(custody._db)
    owner.apply(owner.preview(now=1_700_000_000))
    custody._db.execute("UPDATE federation_retired_obligations SET payload=x'00'")
    custody._db.commit()
    with pytest.raises(ArchiveIntegrityError, match='archive'):
        custody.federation.obligation('home', 'old', 'peer')


def test_preview_scope_and_digest_cannot_be_substituted(custody):
    settled(custody)
    owner = FederationRetirement(custody._db)
    plan = owner.preview(now=1_700_000_000)
    forged = {**plan, 'scope': 'foreign'}
    forged['digest'] = hashlib.sha256(json.dumps({k:v for k,v in forged.items() if k != 'digest'},
        sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    with pytest.raises(ValueError, match='scope'):
        owner.apply(forged)
    assert custody.federation.capacity()['rows']['bridge_obligations'] == 1


def test_automatic_compaction_is_bounded_and_keeps_uncertain_custody(custody):
    from src.agentbus_federation_retirement_service import AutomaticFederationCompaction
    settled(custody, 'unknown', 'uncertain')
    settled(custody)
    clock = [1_700_000_000]
    worker = AutomaticFederationCompaction(custody, now=lambda: clock[0])
    report = worker.tick()
    assert report['archived'] == 1
    assert custody.federation.obligation('home', 'unknown', 'peer')['state'] == 'uncertain'
    assert custody.federation.obligation('home', 'old', 'peer')['retired']
    before = custody._db.total_changes
    assert worker.tick() is None
    assert custody._db.total_changes == before
    clock[0] += 3600
    assert worker.tick()['archived'] == 0


def test_automatic_compaction_preserves_recent_rows(custody):
    from datetime import datetime, timezone

    from src.agentbus_federation_retirement_service import AutomaticFederationCompaction
    settled(custody)
    custody._db.execute('UPDATE bridge_obligations SET updated_at=?',
                        (datetime.now(timezone.utc).isoformat(),))
    custody._db.commit()
    assert AutomaticFederationCompaction(custody).tick()['archived'] == 0
    assert custody.federation.capacity()['rows']['bridge_obligations'] == 1


def test_compaction_batch_does_not_skip_eligible_rows(custody):
    from src.agentbus_federation_retirement_service import AutomaticFederationCompaction
    for index in range(105):
        settled(custody, f'old-{index:03}')
    clock = [1_700_000_000]
    worker = AutomaticFederationCompaction(custody, now=lambda: clock[0])
    assert worker.tick()['archived'] == 100
    clock[0] += 3600
    assert worker.tick()['archived'] == 5
    assert custody.federation.capacity()['rows']['bridge_obligations'] == 0


def test_compaction_transaction_failure_preserves_all_originals(custody):
    import sqlite3
    settled(custody, 'a')
    settled(custody, 'b')
    custody._db.execute("""CREATE TRIGGER deny_second_archive BEFORE INSERT ON federation_retired_obligations
        WHEN NEW.origin_message_id='b' BEGIN SELECT RAISE(ABORT,'injected storage failure'); END""")
    custody._db.commit()
    owner = FederationRetirement(custody._db)
    with pytest.raises(sqlite3.IntegrityError, match='storage failure'):
        owner.apply(owner.preview(now=1_700_000_000))
    assert custody.federation.capacity()['rows']['bridge_obligations'] == 2
    assert custody._db.execute('SELECT count(*) FROM federation_retired_obligations').fetchone()[0] == 0


def test_archive_capacity_exhaustion_preserves_original_custody(custody, monkeypatch):
    from src import agentbus_federation_retirement_service as retirement
    settled(custody)
    monkeypatch.setattr(retirement, 'MAX_ROWS', 0)
    owner = FederationRetirement(custody._db)
    with pytest.raises(ValueError, match='capacity exhausted'):
        owner.apply(owner.preview(now=1_700_000_000))
    assert custody.federation.capacity()['rows']['bridge_obligations'] == 1
    assert custody._db.execute('SELECT count(*) FROM federation_retired_obligations').fetchone()[0] == 0


def test_offline_preview_apply_and_database_lease(tmp_path):
    import subprocess
    import sys
    from pathlib import Path

    from src.agentbus_channel_migration_service import database_lease
    path = tmp_path / 'offline.sqlite3'
    store = MessageStore(path)
    settled(store)
    store.close()
    plan = tmp_path / 'plan.json'
    command = [sys.executable, str(Path(__file__).resolve().parents[1] / 'scripts/federation_retention.py'),
               '--database', str(path), '--plan', str(plan)]
    with database_lease(path):
        blocked = subprocess.run(command, capture_output=True, text=True)
        assert blocked.returncode != 0 and not plan.exists()
    preview = subprocess.run(command, capture_output=True, text=True)
    assert preview.returncode == 0, preview.stderr
    assert plan.stat().st_mode & 0o777 == 0o600
    result = subprocess.run([*command, '--apply'], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['archived'] == 1
    store = MessageStore(path)
    try:
        assert store.federation.obligation('home', 'old', 'peer')['retired'] is True
    finally:
        store.close()
