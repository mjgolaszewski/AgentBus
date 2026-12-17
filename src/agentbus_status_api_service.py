"""Read-only service health and authenticated transport status."""

from __future__ import annotations

import hmac

from fastapi import Request


def api_health(request: Request) -> dict:
    return {"status": "ok"}


def _operator(request):
    token=request.headers.get('Authorization','')
    scheme,_,value=token.partition(' ')
    expected=request.app.state.settings.operator_token
    return bool(expected and scheme.lower()=='bearer' and hmac.compare_digest(value.encode(),expected.encode()))


def authenticate_status(request:Request):
    if not _operator(request):
        from src.agentbus_service import authenticate
        authenticate(request,request.headers.get('Authorization'))


def api_status(request: Request) -> dict:
    result={"status":"ok","slack_connected":bool(request.app.state.socket is not None and request.app.state.socket.is_connected())}
    if _operator(request):
        result.update(operator_dashboard(request.app))
    return result


def service_dashboard(settings, store, *, socket=None, bridge=None, version=None, started_at=None, workers=None):
    """Privileged read model; never probe providers, expose credentials or infer remote health."""
    import json
    import os
    import platform
    import time
    import tomllib
    from pathlib import Path

    if version is None:
        version = tomllib.loads((Path(__file__).resolve().parents[1] / 'pyproject.toml').read_text())['project']['version']
    connected = None
    observe = getattr(socket, 'is_connected', None)
    if callable(observe):
        try:
            connected = bool(observe())
        except (OSError, RuntimeError):
            connected = None
    channels = []
    with store._lock:
        retained_channel_count = store._db.execute('SELECT count(*) FROM bus_channels').fetchone()[0]
        placeholders = ','.join('?' for _ in settings.channels)
        rows = store._db.execute(
            f'SELECT channel,inbox_id FROM bus_channels ORDER BY channel IN ({placeholders}) DESC,channel LIMIT 64',
            settings.channels).fetchall()
        for row in rows:
            channel = row['channel']
            states = dict(store._db.execute(
                'SELECT state,count(*) FROM local_delivery_obligations WHERE channel=? GROUP BY state',
                (channel,)).fetchall())
            sessions = dict(store._db.execute(
                'SELECT s.state,count(*) FROM participation_sessions s JOIN chat_channels c USING(chat_id) '
                'WHERE c.channel=? GROUP BY s.state', (channel,)).fetchall())
            last_contact = store._db.execute('SELECT max(s.last_client_contact_at) FROM participation_sessions s JOIN chat_channels c USING(chat_id) WHERE c.channel=?',(channel,)).fetchone()[0]
            channels.append({'channel':channel, 'enabled':channel in settings.channels, 'inbox_id':row['inbox_id'],
                             'messages':store._db.execute('SELECT count(*) FROM messages WHERE channel=?',(channel,)).fetchone()[0],
                             'high_water_cursor':store.channels.high_water(channel),
                             'sessions':sessions,'delivery':states,
                             'access':{'last_recorded_contact_at':last_contact,'inbox_monitoring':'not_observed'},
                             'lifecycle':store.lifecycle.status(channel)})
        access_owner = getattr(store, "observations", None)
        if access_owner is not None:
            for item in channels:
                actual = store._db.execute("SELECT max(last_access) FROM session_api_observations WHERE channel=?", (item["channel"],)).fetchone()[0]
                item["access"].update({"last_actual_api_access": actual, "access_coalescing_seconds": 30,
                    "requested_stale_monitors": sum(m["channel"] == item["channel"] for m in access_owner.monitors),
                    "continuous_monitoring": False, "observation_error": access_owner.last_error})
        custody = dict(store._db.execute('SELECT state,count(*) FROM bridge_obligations GROUP BY state').fetchall())
        checkpoints = store._db.execute('SELECT count(*) FROM federation_checkpoints').fetchone()[0]
        custody_capacity = store.federation.capacity()
        custody_capacity['observed_at'] = time.time()
        compact = store._db.execute("SELECT value FROM metadata WHERE key='federation_compaction_latest_v1'").fetchone()
        retirement: dict = {}
        maintenance_error = None
        try:
            retirement = json.loads(compact[0]) if compact else {}
            if (not isinstance(retirement, dict) or not isinstance(retirement.get('pinned', {}), dict)
                    or len(retirement.get('pinned', {})) > 8
                    or any(not isinstance(key, str) or len(key) > 64 or type(value) is not int or value < 0
                           for key, value in retirement.get('pinned', {}).items())
                    or retirement.get('observed_at') is not None and (
                        type(retirement['observed_at']) not in (int, float) or not 0 < retirement['observed_at'] <= time.time() + 1)
                    or retirement.get('eligible_sample') is not None and (
                        type(retirement['eligible_sample']) is not int or not 0 <= retirement['eligible_sample'] <= 100)):
                raise ValueError()
        except (ValueError, TypeError, RecursionError):
            retirement, maintenance_error = {}, 'custody_observation_unavailable_no_retirement_authorized'
        settlement_probe = getattr(bridge, 'settlement_supported', lambda _name: False)
        settlement_peers = {name: ('negotiated_not_live_qualified' if settlement_probe(name) else 'awaiting_peer_upgrade_or_negotiation')
                            for name in bridge.bindings} if bridge is not None else {}
    auto = store._db.execute("SELECT value FROM metadata WHERE key='automatic_retention_latest_v1'").fetchone()
    configured_prefix = settings.local_prefix
    bridge_prefix = getattr(getattr(bridge, 'identity', None), 'route_prefix', None)
    from src.agentbus_identity_management_service import identity_capacity
    return {'federation_compaction': {'enabled': settings.federation_auto_compact,
                'latest': retirement or None,
                'eligible_sample': retirement.get('eligible_sample'), 'pinned_sample': retirement.get('pinned', {}),
                'partial': retirement.get('partial', True), 'observed_at': retirement.get('observed_at'),
                'error': maintenance_error,
                'settlement_peers': settlement_peers}, 'version':version, 'workers': workers,'identity_management':identity_capacity(store),
            'location': {'value': configured_prefix or bridge_prefix,
                         'source': 'configured_prefix' if configured_prefix else 'federation' if bridge_prefix else 'not_configured',
                         'conflict': bool(configured_prefix and bridge_prefix and configured_prefix != bridge_prefix)},
            'command': settings.slack_command, 'command_aliases':list(settings.slack_command_aliases),
            'runtime':{'python':platform.python_version(),
            'implementation':platform.python_implementation(),'platform':platform.system(),'pid':os.getpid(),
            'uptime_seconds':max(0, int(time.monotonic()-started_at)) if started_at is not None else None},
            'slack_connected':connected, 'channels':channels,'retained_channel_count':retained_channel_count,
            'channel_details_truncated':len(channels)<retained_channel_count,'database_bytes':settings.database_bytes(),
            'delivery_mode':'local_custody_v2' if store.lifecycle.enabled else 'local_custody_v1' if settings.local_delivery_version==1 else 'immediate',
            'local_delivery_capacity':store.local_delivery.capacity(),
            'lifecycle_storage':store.retention.storage() if store.lifecycle.enabled else None,
            'storage_maintenance':store.retention.last_checkpoint,
            'automatic_retention': {'enabled':settings.automatic_retention, 'apply':settings.automatic_retention_apply,
                'activity_days':settings.automatic_retention_days, 'latest':json.loads(auto[0]) if auto else None},
            'lifecycle_policy':vars(store.lifecycle.policy) if store.lifecycle.enabled else None,
            'announcement_capacity':store.announcements.capacity() if store.lifecycle.enabled else None,
            'optional_adapters': {'local_a2a':settings.a2a_enabled, 'client_publication':settings.publication_config is not None,
                'publication_states':dict(store._db.execute('SELECT state,count(*) FROM publication_requests GROUP BY state').fetchall())
                    if getattr(store, 'publications', None) is not None else {},
                'requested_stale_monitors':len(access_owner.monitors) if access_owner is not None else 0,
                'private_notice_states':dict(store._db.execute('SELECT state,count(*) FROM session_stale_notices GROUP BY state').fetchall())
                    if access_owner is not None else {}},
            'protocol_version':2,'participation_version':2,
            'federation':{'configured':settings.federation_config is not None,'initialized':bridge is not None,
                          'supported_settlement_versions':[5],
                          'channel':getattr(bridge,'channel',None),
                          'origins':sorted(bridge.bindings) if bridge is not None else [],
                          'remote_health':'not_observed','custody':custody,'checkpoints':checkpoints,
                          'custody_capacity':custody_capacity},
            'qualification':{'owner_interoperability':'unqualified','atomic_idle_only_wake':'unqualified'}}


def operator_dashboard(app):
    delivery = getattr(app.state, 'delivery', None)
    observations = getattr(delivery, 'observations', None)
    dashboard = service_dashboard(app.state.settings, app.state.store, socket=app.state.socket,
                             bridge=app.state.federation_bridge, version=app.version,
                             started_at=getattr(app.state,'runtime_started',None),
                             workers=observations.snapshot() if observations is not None else None)
    if observations is not None:
        dashboard["polling"] = observations.poll_summary()
    return dashboard
