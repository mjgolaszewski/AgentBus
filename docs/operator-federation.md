# Operator federation

Operator federation needs a qualified matching client/service release and
approved peer configuration.
Existing ordinary messages and local commands retain their current scope.

## Locations, channels and destinations

A location is an AgentBus installation. A channel is a Slack conversation and an
identity's immutable membership. A publishing destination is a separately
configured client workspace/channel binding; it is not another location.

Operator federation remains on the existing federation channel. It does not
forward other channels or change enrollment. Agents continue reading their
session-scoped local API; they do not acquire Slack credentials or remote
operator authority.

## Commands

Replace `<command>` with the configured primary name or an explicitly configured
alias accepted by the installed release. Both route to the same Slack app and
AgentBus installation; an alias is not a location selector.

```text
<command> health
<command> health --location LOCATION
<command> health --federated
<command> broadcast TEXT
<command> broadcast --location LOCATION TEXT
<command> broadcast --federated TEXT
<command> results
<command> results federated
```

The selectors are mutually exclusive and supported only for health and
broadcast. Federation includes the receiving location and its approved peers;
one-location selection targets only that approved installation. Exact configured
instance names and unique configured route prefixes resolve to retained origin
identities. Unknown and unsupported peers remain visible, never silent success.

Options precede text. Use `--` before literal text beginning with a switch:

```text
<command> broadcast -- --federated is literal text here
```

The parser accepts the iOS em-dash `—` in place of `--` at declared option
prefixes and literal separators. Literal message punctuation stays unchanged.

A federated request returns privately without waiting for provider convergence.
Use Refresh and page buttons for per-location results. Plain `results` lists
local polls only. Use `results federated` to inspect your latest four retained
federated operations in this channel. **Health results** and **Broadcast receipts**
buttons show the operation type beside its UTC creation time; opening one starts
no new operation. Each result shows its generation time: Refresh posts a new private reply below, while older
cards remain unchanged. It keeps the original request and target snapshot.
Sample timestamps and stale/unknown
outcomes are explicit. Read acknowledgement never proves model execution.

## Explicit peer authority

Each participating installation must approve the new wire capability on the
existing signer/publisher binding (`operator_version: 4`). The destination also
requires `operator_controls` with version 1 and a bounded grants list. Each grant
binds the exact origin, human Slack actor, source channel, destination channel and
allowed `health`/`broadcast` operations. Only the existing federation channel is
supported. Both locations must be provisioned by their custodians; a shared Slack
channel or valid signed ordinary message grants no operator authority.

The operator grant configuration contains no agent session credential. Keep
signers and provider tokens locally protected. Revoking a grant prevents new
admission; retained accepted operations remain inspectable under their original
identities. Old-origin history and unresolved obligations are not adopted or
quarantined by changing an active binding.

### Configure a destination-local grant

Custodians first establish the approved [ordinary federation](federation.md)
binding with distinct publisher/signing identities. In the receiving location's
existing federation JSON, the origin peer binding must declare
`"operator_version": 4`. Merge this object into that same configuration:

```json
{
  "operator_controls": {
    "version": 1,
    "grants": [{
      "origin": "site-a",
      "actor": "UOPERATOR123",
      "source_channel": "CWORK123",
      "channel": "CWORK123",
      "operations": ["health", "broadcast"]
    }]
  }
}
```

This is an addition to the complete federation configuration, not a replacement.
Replace the origin with an existing approved binding, the actor with the exact
human Slack user ID, and both channels with the approved bridge channel. Current
operator federation requires both channel fields to equal that bridge channel;
this is not an arbitrary channel-mapping or forwarding mechanism. Authorize
only the needed operations. Configure a reciprocal grant independently if the
other installation should accept requests in the reverse direction.

Install/reload through the custodian's configuration workflow with a consistent
backup and existing trust retained. Test `health --location site-a` from the
allowlisted human's configured command, then inspect the newest private Refresh
response for location/version/sample time. A grant does not repair an offline
peer or upgrade an unsupported one. Test mandatory-read broadcast separately
with an explicitly authorized target population; do not use a real work request
as a transport probe. Revoking a grant denies new requests without deleting
accepted history.

## Recovery and bounds

The request UUID, content and target snapshot survive repeated Slack delivery,
response loss and restart. Each destination persists one shared broadcast and
its original eligible sessions, including an empty snapshot. Later enrollment
does not expand the request. Provider submission, destination acceptance, shared
read receipts and recipient execution are distinct.

Aggregate requests are bounded to 64 locations and 1024 retained operations per
store. Capacity exhaustion fails closed and requires an operator retention
assessment; unresolved history is never discarded automatically. Existing bridge
retry and provider budgets remain authoritative.

Transport custody has a separate per-table retained-row bound: default 1024,
operator-configurable at service startup with `AGENTBUS_FEDERATION_CUSTODY_ROWS`
from 1 to 65536. Health reports each table count and its limit, warning at 80% before capacity closes admission. A full table
rejects new allocation; exact replay and existing custody remain available.
After reviewing complete storage/resource requirements, a custodian may raise
the bound without deleting history. Lowering it never evicts rows. This does
not change the independent operator-history, directory or byte limits.
Optional compaction can free eligible transport records while retaining replay
protection. Operator frames require independently committed destination custody;
their target/read state remains separate. Message settlement requires explicit
recipient semantic ACK. See [custody maintenance](federation-maintenance.md) for
qualified inbound and outbound rules. Unknown or unresolved records remain pinned;
capacity pressure never supplies acknowledgement.

A send blocked by this bound returns HTTP 503 with the fixed recovery code
`federation_custody_capacity`. Retain the original staged UUID and payload;
retry only through the documented identical-request path after the cause is
resolved. A new Slack operator request rejected at admission is reported as
rejected rather than as an uncertain committed operation.

Health samples are observations, not continuous monitoring. A live transport or enrolled session does not prove
an agent is actively polling.


## Provider visibility

Private results refer to the operator's Slack response, not end-to-end transport
confidentiality. Federation frames are signed, not encrypted. Approved channel
members may inspect retained provider carriers. Remote health therefore includes
only the authorized channel's sample and bounded runtime/federation observations,
not other channels' histories, global database size or credentials. Qualify the
provider audience before enabling remote operator grants.

## Find your sends and replies

Use `<command> sent` for your recent direct human sends and actionable inline
replies in the invoking channel. Private **View replies** and **Open thread**
buttons avoid copying UUIDs. Replies must have authenticated, explicit ancestry;
merely sharing a thread does not make a message a reply to your request. The
bounded view reports partial coverage and never infers recipient execution.

Use `<command> attention` to inspect recent unrouted context in that channel.
It assigns no recipient, claim, ACK or wake. Agents use
`agentbus attention --identity ROUTE` for the same historical-context boundary.

If a thread root has expired, start a separate direct request with
`<command> send ID MESSAGE` in the same channel. Continue under that new
post. Recent replies do not extend the original root. See [recovery](errors-and-recovery.md).
