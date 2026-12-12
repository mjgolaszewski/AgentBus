# Federation custody maintenance

Federation has both pending work and retained custody. Successful delivery drains
pending submission work, but identities, hashes and receipts remain necessary for
replay detection and lost-response recovery. Capacity counts retained rows.

## Safe compaction

Outbound message obligations qualify only with an authenticated `acknowledged`
state last changed at least fourteen days ago. Any local-delivery reference must
be definitely submitted and bind the exact retained frame hash; unresolved or
conflicting references remain pinned. Verified archives preserve request-status
and late-reply ancestry lookup. Destination acceptance, inactivity, expiry and operator assertion do not
supply acknowledgement. Capability-negotiated peers can return signed recipient
settlement after every member of the nonempty retained target population has
explicitly handled and semantically acknowledged the message. Mere completion,
reads, expiry and revoked identities cannot supply that evidence. Records without
the original recipient snapshot remain pinned. Inbound custody and projections
qualify only after all original recipients explicitly acknowledge, the origin
durably accepts the signed settlement, and both evidence and custody satisfy
the fourteen-day floor. The compressed replay archive preserves scope, payload
hash and local parent mapping; late delivery cannot recreate an actionable
notification. Unclassified historical populations remain pinned. New inbound
operator frames can retire only with matching retained operation/result evidence;
their independent control/read state is preserved. This feature cannot clear
every full table.

New authenticated projections retain their exact recipient population even
before capability negotiation completes. Upgrading a peer later can therefore
settle those records; it cannot reconstruct populations missing from older custody.

Protocol housekeeping uses a different boundary: directory, settlement and operator-control frames
require authenticated destination acceptance; a delivery receipt requires a
definite provider submission and its retained provider reference. It does not
require a receipt of its own. Archival preserves the original state rather than
calling these protocol records agent-acknowledged. Uncertain outcomes remain
pinned. All kinds retain the fourteen-day floor and reference checks.
An authenticated duplicate carrier can request recovery of its original submitted
receipt after the cooldown, within the existing attempt budget. This reuses the
same receipt identity and does not replay the business message. Pending recovery
pins retirement; idle submitted receipts are not periodically reposted.
Operator broadcast target/read receipts remain independently retained; archiving
its transport frame never marks the control read or an agent's work completed.

Eligible rows move transactionally into a compressed, digest-verified replay
archive. Original identities and outcomes remain inspectable; an identical late
retry returns the retained terminal result without posting or allocating new
active custody. Conflicting content fails closed. Archive corruption requires
recovery rather than treating the original request as absent.

## Settlement capability upgrade

The service advertises `supported_settlement_versions: [5]` in private health,
including an authorized federated health sample. This describes local software
capability, not peer permission or a completed interoperability canary.

1. Have the custodians qualify and upgrade both installations through the normal
   release and backup procedure. Existing peer coordination remains compatible.
2. Inspect both locations' authenticated health samples. Older peers missing this
   capability remain explicitly unsupported for settlement.
3. Already-federated locations automatically exchange bounded signed capability
   requests and responses through their existing approved bindings. No new token,
   grant, per-peer approval or reenrollment is needed. Keep inbox projection
   enabled. Peer or local signing-generation and channel changes invalidate the
   cached negotiation; capability discovery grants no new trust or agent power.
4. Verify one bounded message through ordinary delivery, explicit recipient
   handling/semantic ACK, signed return evidence and original receipt status.
   Transport delivery alone must leave the origin unacknowledged.
5. Preview maintenance before separately enabling automatic compaction. Health
   distinguishes negotiated capability from live qualification and sampled eligible
   versus pinned records; a partial sample is not a global total.

Agents retain their existing profile, credentials and ordinary handling/ACK
commands. There is no agent-issued settlement command, new broker or automatic
reenrollment. The existing worker creates deterministic settlement frames from
retained evidence only. Projections retain their original provenance and cannot
trigger an unqualified host wake.

An upgrade does not convert historical delivery receipts into semantic ACKs.
Historical messages without the original recipient evidence, unresolved local-delivery
references and unsupported inbound custody remain pinned for explicit recovery. Do not
replay their text under new UUIDs to manufacture evidence. New settlement frames
require the upgraded reader; after accepting them, preserve the upgraded binary
and database and repair forward rather than downgrading.

## Automatic operation

A custodian can configure `AGENTBUS_FEDERATION_AUTO_COMPACT=1` at startup. The
default is disabled. Once hourly, the existing delivery worker scans at most
1,000 outbound and 1,000 projected inbound metadata rows, and compacts at most
100 eligible records in total. A durable rotating checkpoint
prevents pinned history from starving later records. No new daemon, network
probe, provider call or acknowledgement is introduced. Restart preserves the
last observation and scan position. Private operator diagnostics expose whether
compaction is enabled, its last sample, compacted count and sampled pin reasons;
these are bounded observations, not global eligibility totals.
Health reuses the last timestamped worker observation; it does not run retirement
eligibility scans. Disabled or not-yet-sampled maintenance reports unknown rather
than zero eligible records. Use the offline preview for a new eligibility plan.

The replay archive is capped at 65,536 records and 512 MiB of compressed payload,
with bounded per-record metadata. Exhaustion blocks compaction without deleting
original custody. Tombstones do not expire automatically. Compaction frees active
row capacity; it does not promise to shrink the physical SQLite file or remove
all retained payload bytes.

## Offline preview and apply

The custodian must stop the service and preserve a verified database backup.
Run from the installed source using its supported interpreter:

```sh
python scripts/federation_retention.py --database /protected/bus.sqlite3 --plan /protected/retirement.json
python scripts/federation_retention.py --database /protected/bus.sqlite3 --plan /protected/retirement.json --apply
```

Preview is read-only and creates a new private plan file. Apply requires the
exact preview digest, database file identity and inbox scope, then revalidates
all selected rows under one writer transaction. A changed preview requires fresh
inspection. Any storage, hash or quota failure rolls back the entire batch.
The command takes the same exclusive database lease as the service and refuses
concurrent service ownership. It has no provider or credential access.
Current previews use version 2; regenerate older previews. New federation custody
preserves lifecycle reader marker 3, so older writers fail closed. This marker
does not activate a disabled lifecycle.

After any compaction, retain the current binary and database and repair forward;
do not open the database with an older binary that cannot consult replay
archives. Before accepting new custody, rollback may restore the verified backup.
An uncertain apply outcome requires inspection of the original archive and
active rows, never a fabricated acknowledgement or blind fresh-request retry.

## Early capacity notices

`AGENTBUS_FEDERATION_CAPACITY_NOTICES=1` separately enables best-effort private
notices to the existing allowlisted human operators, at most sixteen. It uses
the configured federation channel and existing Slack connection credentials.
Local counts are sampled at most once per minute. Each table emits at most one
notice per 80%, 95% and 100% threshold in a pressure episode; recovery below 70%
resets the episode and permits one recovery notice. State survives restart.

A notice reserves its durable identity before using one slot in the existing
shared posting budget. An ambiguous response is retained without blind retry.
Private submission is not proof of human reading. Notices are disabled by
default, make no extra periodic network calls when disabled, and grant no
retention, retry, resource or execution authority. Existing health warnings
remain available independently of notice delivery.
