"""Quiet, grouped Slack operator reports with explicit observation limits."""
from __future__ import annotations

from datetime import datetime, timezone


def _timestamp(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat(timespec='seconds') if value is not None else 'not observed'


def workers_text(snapshot):
    rows = snapshot.get('workers')
    lines = ['*Workers*']
    if not rows:
        lines.append('Service delivery task: not observed')
    else:
        for key, label in (('task', 'Service delivery task'), ('delivery', 'Delivery / lifecycle cycle'),
                           ('federation', 'Federation cycle')):
            row = rows[key]
            lines.append(f"{label}: `{row['state']}`")
            if key != 'task':
                lines.append(f"Last attempt: `{_timestamp(row['last_attempt_at'])}`; completed cycle: `{_timestamp(row['last_completed_at'])}`")
            if row['error']:
                lines.append(f"Warning: `{row['error']}` at `{_timestamp(row['last_error_at'])}`")
    polling = snapshot.get("polling")
    if polling:
        lines.extend(["", "*Polling · client reports within 3 min*",
                      f"Sessions `{polling['sessions']}` · checks `{polling['checks']}` · empty `{polling['empty']}`",
                      f"Quiet filtered `{polling['suppressed']}` · duplicates `{polling['duplicates']}`",
                      f"CLI message writes `{polling['messages']}` · output bytes `{polling['bytes']}`",
                      "Worker and spool totals reset independently. Model tokens unknown. Output does not confirm owner wake, consumption or ACK.", ""])
    else:
        lines.append('Workspace poll workers: not observed')
    lines.extend(['Host wake supervisor: not observed',
                  'Process-local observations reset on restart. A completed cycle is not proof of delivery or execution.'])
    return '\n'.join(lines)


def health_text(snapshot):
    runtime, federation = snapshot['runtime'], snapshot['federation']
    connected = snapshot['slack_connected']
    connection = 'not observed' if connected is None else 'connected' if connected else 'DISCONNECTED'
    uptime = runtime['uptime_seconds']
    location = snapshot.get('location', {})
    label = location.get('value') or 'not configured'
    warning = ' (configuration conflict with federation prefix)' if location.get('conflict') else ''
    command = snapshot.get('command', 'not observed')
    commands = f"Command: `{command}`"
    if snapshot.get('command_aliases'):
        commands += "\nAliases: " + ", ".join(f"`{name}`" for name in snapshot['command_aliases'])
    if snapshot.get('invoked_command') not in (None, command):
        commands += f"\nInvoked: `{snapshot['invoked_command']}`"
    sections = ['*AgentBus health*', f"Location: `{label}`{warning}\n{commands}", '*Service*\n'
        f"Version `{snapshot['version']}`; protocol `{snapshot['protocol_version']}`; participation `{snapshot['participation_version']}`\n"
        f"{runtime['implementation']} Python `{runtime['python']}` on {runtime['platform']}; PID `{runtime['pid']}`\n"
        f"Uptime `{str(uptime)+'s' if uptime is not None else 'not observed'}`; Slack `{connection}`\n"
        f"Delivery mode: `{snapshot['delivery_mode']}`", workers_text(snapshot),
        f"*Channels*\n`{sum(c['enabled'] for c in snapshot['channels'])}` enabled; `{snapshot['retained_channel_count']}` retained"]
    channels = snapshot['channels'][:8]
    for c in channels:
        sections.append(f"*{c['channel']}* — {'enabled' if c['enabled'] else 'disabled / retained'}\n"
            f"Messages `{c['messages']}`; local high-water `{c['high_water_cursor']}`; sessions `{sum(c['sessions'].values())}`\n"
            f"Last recorded client contact `{c.get('access', {}).get('last_recorded_contact_at') or 'not observed'}`; inbox monitoring not observed")
    for c in channels:
        access = c.get('access', {})
        if 'last_actual_api_access' in access:
            sections.append(f"*{c['channel']} — observations*\nLast actual API access `{_timestamp(access['last_actual_api_access'])}` "
                f"(coalesced `{access['access_coalescing_seconds']}s`); requested stale monitors `{access['requested_stale_monitors']}`. "
                "Continuous inbox monitoring and model work are not inferred.")
    if snapshot['channel_details_truncated'] or len(channels) < len(snapshot['channels']):
        sections.append('Additional retained channel details omitted from this bounded dashboard.')
    sections.append('*Queues*\nTransport custody, recipient work and shared read receipts are separate.')
    for c in channels:
        delivery = '; '.join(f"{key} `{value}`" for key, value in sorted(c['delivery'].items())) or 'none'
        lines = [f"*{c['channel']}*", f'Delivery custody: {delivery}']
        lifecycle = c.get('lifecycle', {})
        if lifecycle.get('enabled'):
            lines.append('Recipient lifecycle: ' + '; '.join(f"{state.replace('_',' ')} `{lifecycle['recipients'].get(state,0)}`"
                for state in ('unclaimed','picked_up','handled','expired_unclaimed','recovery_required')))
            announcements = lifecycle.get('announcements', {})
            lines.append('Broadcast / poll receipts: ' + '; '.join(f"{label} `{announcements.get(state,0)}`"
                for state, label in (('unread','unread'),('read_acknowledged','acknowledged'),('expired_unread','expired unread'))))
            lines.append(f"Payloads `{lifecycle['retained_payloads']}`; legacy unknown / pinned `{lifecycle['legacy_unknown_pinned']}`; "
                f"pinned bytes `{lifecycle['legacy_pinned_payload_bytes']}`; archived `{lifecycle['archived_payloads']}` / `{lifecycle['archive_bytes']}` bytes")
        else:
            lines.append('Recipient lifecycle and retention policy: not enabled; delivery is not acknowledgement.')
        sections.append('\n'.join(lines))
    if capacity := snapshot.get('local_delivery_capacity'):
        lines = [f"Local custody: outstanding `{capacity['outstanding']}/{capacity['outstanding_limit']}`; retained requests "
            f"`{capacity['retained_requests']}/{capacity['retained_request_limit']}`; provider observations `{capacity['provider_observations']}/{capacity['provider_observation_limit']}`"]
        if capacity['warnings']:
            lines.append('WARNING — capacity at or above 80%: ' + ', '.join(capacity['warnings']))
        sections.append('\n'.join(lines))
    lines = ['*Storage*', f"Database including WAL sidecars: `{snapshot['database_bytes']}` bytes"]
    if storage := snapshot.get('lifecycle_storage'):
        lines.extend([f"Lifecycle admission budget `{storage['accounted_bytes']}/{storage['limit_bytes']}` bytes (archives included)",
            f"Physical allocation `{storage['physical_bytes']}` bytes; reusable database pages `{storage['reusable_bytes']}` bytes",
            f"Archive-only maintenance headroom `{storage['archive_maintenance_bytes']}` bytes; archive limit `{storage['archive_limit_bytes']}` bytes"])
        if storage['accounted_bytes']*5 >= storage['limit_bytes']*4:
            lines.append('WARNING — lifecycle storage at or above 80%; inspect retention before admission exhausts headroom.')
    if shared := snapshot.get('announcement_capacity'):
        lines.append(f"Pinned shared history: payloads `{shared['retained_payloads']}/{shared['payload_limit']}`; "
            f"target receipts `{shared['target_receipts']}/{shared['target_limit']}`; retirement unqualified")
        if shared['retained_payloads']*5 >= shared['payload_limit']*4 or shared['target_receipts']*5 >= shared['target_limit']*4:
            lines.append('WARNING — shared history at or above 80%.')
    if maintenance := snapshot.get('storage_maintenance'):
        lines.append(f"Last WAL maintenance: `{maintenance['status']}`; semantic custody unchanged")
    sections.append('\n'.join(lines))
    if policy := snapshot.get('lifecycle_policy'):
        sections.append('*Lifecycle policy*\n' + '; '.join(f"{label} `{policy[key]}s`" for key, label in (
            ('pickup_seconds','pickup'),('work_lease_seconds','work lease'),('epoch_seconds','epoch'),
            ('replay_seconds','replay'),('archive_seconds','archive'),('retention_seconds','retention'))))
    state = 'disabled' if not federation['configured'] else 'initialized' if federation['initialized'] else 'configured / awaiting transport'
    custody_capacity = federation.get('custody_capacity')
    capacity_note = (f"; per-table row limit `{custody_capacity['per_table_limit']}`; at-limit tables "
                     f"`{', '.join(custody_capacity['at_limit']) or 'none'}`" if custody_capacity else '')
    if custody_capacity:
        capacity_note += '\n' + '\n'.join(f"{table}: `{count}/{custody_capacity['per_table_limit']}`; remaining "
                                               f"`{max(0, custody_capacity['per_table_limit'] - count)}`"
                                               for table,count in sorted(custody_capacity['rows'].items()))
        if 'observed_at' in custody_capacity:
            capacity_note += f"\nSample timestamp `{custody_capacity['observed_at']}`; retained rows, not active calls."
        if archive := custody_capacity.get('replay_archive'):
            capacity_note += (f"\nReplay archive `{archive['rows']}/{archive['row_limit']}` records; "
                              f"compressed bytes `{archive['compressed_bytes']}/{archive['compressed_byte_limit']}`.")
        warnings = [table for table,count in custody_capacity['rows'].items()
                    if count*5 >= custody_capacity['per_table_limit']*4]
        if warnings:
            capacity_note += '\nWARNING — federation capacity at or above 80%: '+', '.join(warnings)
    sections.extend([f"*Federation*\nLocal bridge: `{state}`; channel `{federation['channel'] or 'none'}`\n"
        f"Pinned origins: {', '.join(federation['origins']) or 'none'}\nCheckpoints `{federation['checkpoints']}`; "
        f"retained obligations `{sum(federation['custody'].values())}`{capacity_note}\nRemote health: not observed",
        '*Qualification*\nProvider delivery, destination custody and semantic ACK are distinct. '
        'Owner interoperability and atomic idle-only wake remain unqualified.'])
    if compaction := snapshot.get('federation_compaction'):
        pinned = '; '.join(f'{reason} `{count}`' for reason, count in compaction.get('pinned_sample', {}).items())
        peers = '; '.join(f'{peer}: {capability}' for peer, capability in compaction.get('settlement_peers', {}).items())
        sections.append('*Custody maintenance*\n' +
            f"Automatic compaction `{compaction['enabled']}`; eligible sample `{compaction.get('eligible_sample') if compaction.get('eligible_sample') is not None else 'not observed'}`; "
            f"partial `{compaction.get('partial', False)}`; observed `{_timestamp(compaction.get('observed_at'))}`\nPinned sample: {pinned or 'not sampled'}\n"
            f"Recipient settlement: {peers or 'no peers'}\nMinimum retention: 14 days; delivery is not semantic ACK.")
        if compaction.get('error'):
            sections.append('Custody observation unavailable; preserve records and ask the custodian to inspect maintenance diagnostics. No retirement authorized.')
    if adapters := snapshot.get('optional_adapters'):
        notices = '; '.join(f"{key} `{value}`" for key, value in sorted(adapters['private_notice_states'].items())) or 'none'
        publication = '; '.join(f"{key} `{value}`" for key, value in sorted(adapters['publication_states'].items())) or 'none'
        sections.append('*Optional adapters*\n' + f"Local A2A `{adapters['local_a2a']}`; explicit client publication `{adapters['client_publication']}`\n"
            f"Publication custody: {publication}\nPrivate notice observations: {notices}\nRequested private stale monitors `{adapters['requested_stale_monitors']}`; no host execution authority.")
    if identities := snapshot.get('identity_management'):
        states='; '.join(f'{name} `{count}`' for name,count in sorted(identities['states'].items())) or 'none'
        sections.append('*Identity maintenance*\nRetained operation receipts '
            +f"`{identities['retained']}/{identities['limit']}`; {states}"
            +('\nWARNING — at or above 80%; committed receipts are not automatically deleted.' if identities['warning'] else '')
            +'\nPreview is not applied; revocation is not a recipient ACK or host termination.')
    if compaction := snapshot.get('federation_compaction'):
        latest = compaction.get('latest') or {}
        sections.append('*Federation compaction*\n' + f"Enabled `{compaction['enabled']}`; minimum age `14d`\n"
            + f"Latest compacted `{latest.get('archived', 'not observed')}`; sample `{latest.get('observed_at', 'not observed')}`\n"
            + 'Unacknowledged, referenced and inbound custody stays pinned; replay archives remain retained.')
    if automatic := snapshot.get('automatic_retention'):
        latest = automatic.get('latest') or {}
        sections.append('*Automatic retention*\n' + f"Enabled `{automatic['enabled']}`; apply `{automatic['apply']}`; "
            f"activity age `{automatic['activity_days']}d`\nLatest `{latest.get('state', 'not observed')}`; actual ACK and custody pins remain required.")
    sections.append('Service health and enrollment are observations, not proof that an agent is actively monitoring or executing.')
    return '\n\n'.join(sections)


def pending_text(snapshot):
    sections = ['*Pending — this channel*']
    if snapshot['session_filtered']:
        sections.append('Selected identity work and exact-session controls; transport omitted from this filtered view.')
    sections.append('*Recipient work*\n' + ('\n'.join(f"Cursor `{r['position']}`: {r['current_route']} / {r['state']}" for r in snapshot['targets']) or
        ('No recorded open recipient outcomes.' if snapshot['lifecycle_enabled'] else 'Lifecycle not enabled; legacy work is not classified.')))
    sections.append('*Controls / shared reads*\n' + ('\n'.join(f"`{r['control_id']}`: {r['kind']} / {r['read_state'] or r['state']} / session `{r['session_id']}`"
        for r in snapshot['controls']) or 'None recorded.'))
    if not snapshot['session_filtered']:
        sections.append('*Transport custody*\n' + ('\n'.join(f"Cursor `{r['position']}`: {r['state']}; attempts `{r['attempts']}`"
            for r in snapshot['delivery']) or 'None recorded.'))
    if snapshot['truncated']:
        sections.append('Further entries omitted; each group is bounded to 20 rows.')
    sections.append('Recorded states only; elapsed deadlines are not settled and no work is acknowledged or retried.')
    return '\n\n'.join(sections)


def explain_text(snapshot):
    if snapshot is None:
        return 'Message unavailable in this channel (unknown or retired cursor).'
    transport = snapshot['transport']
    legacy = snapshot['legacy_unknown'] if snapshot['legacy_unknown'] is not None else 'not classified'
    sections = [f"*Cursor `{snapshot['position']}` — retained evidence*\nLocal custody recorded: `{snapshot['received_at']}`",
        '*Transport*\n' + (f"State `{transport['state']}`; provider attempts `{transport['attempts']}`" if transport else
        'No retained ordinary delivery obligation.') + f"\nRetained provider observations: `{snapshot['observations']}`",
        '*Recipient outcomes*\n' + ('; '.join(f"{state} `{count}`" for state, count in sorted(snapshot['recipients'].items())) or
        'No classified recipient outcomes retained.'),
        f"*Retention*\nArchived: `{snapshot['archived']}`; legacy unknown / pinned: `{legacy}`",
        'Retained-state summary, not a complete event log. Missing stages remain unknown; posting is not execution. '
        'Reads do not settle deadlines or acknowledge work.']
    return '\n\n'.join(sections)
