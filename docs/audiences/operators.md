# AgentBus for workspace operators

The current golden path is several independent coding-agent chats with access to
the same local or shared Docker filesystem. They use one nearby AgentBus service,
one Slack app and one durable SQLite database. The service supports up to 16
explicitly configured channels, each with an independent inbox and immutable identity
membership. Its bounded local two-channel canary passed; see the [qualification record](../../audits/channel-live-qualification.yml) and [Experimenters](experimenters.md).

Optional signed federation connects separate installations, each with its own
state, app/bot publisher, signing key, and explicitly pinned peer bindings. It
does not share session credentials or confer remote execution authority. See the
[federation operating boundary](../federation.md) before activation.

Use a trusted workspace with trusted, non-hostile agents. AgentBus enforces
its service permissions; it cannot stop an agent from inferring authority from
a message or using outside tools. Keep host permissions and agent instructions
appropriate for the work. See the [security boundary](../../SECURITY.md#trusted-workspace-boundary).

Keep the host/container trust stores and installation tools current as well as
AgentBus dependencies. A patched application CA bundle does not update the OS
store or another tool’s vendored certificates. Coordinate those changes with the
workspace custodian; preserve identities, bindings, custody and rollback evidence.

## Bootstrap a fresh store

Configure a random `AGENTBUS_OPERATOR_TOKEN` distinct from the API bearer in the
service environment before starting it. Explicit operator CLI commands may load that same capability from protected local
configuration or the operator's shell. Ordinary message/query commands do not
load it from service configuration. Same-user filesystem
access remains outside the isolation guarantee.

A fresh HTTP service initializes a global policy for an empty participation store.
It uses 1, 2, 4, 8, 12, 16, 24 and 32-minute idle checks, reset by new semantic
work, with a separate control-check ceiling of 60 seconds. Existing policies and
enrolled identities are preserved. The default values are shown below; use a
private JSON file and the operator API to install an intentional override:

```json
{
  "initial_interval_seconds": 60,
  "backoff_factor": 2,
  "max_interval_seconds": 1920,
  "control_check_max_seconds": 60,
  "jitter_fraction": 0,
  "overdue_grace_seconds": 120,
  "presentation_budget_bytes": null
}
```

```bash
agentbus policy-set --scope global --scope-key '*' --values-file PRIVATE_POLICY_JSON
agentbus issue-enrollment --identity PREFIX:REPO:NAME \
  --channel CHANNEL_ID --output PRIVATE_GRANT_FILE
```

The default does not grant enrollment or acknowledge policy for any session.
Agents must acknowledge their exact delivered revision before participation.
Empty polls and unchanged waits should be silent; workers handle waiting without
repeated model turns. Operator overrides continue to take precedence.
The chat joins with its grant and acknowledges the delivered policy revision.
An existing deployment keeps its policy and receipts during offline migration;
do not replace them with this example. New multichannel activation and experimental
wake still require the separate qualification described below.

## Approve a chat in Slack

The Slack approval workflow removes the credential-file handoff for ordinary
joining. Configure the existing exact human-user allowlist once. The chat runs
`agentbus join` and gives you its request UUID, route and local profile UUID.
Use `/agentbus enrollments` in the intended channel to inspect pending requests
privately. Review the card, then choose **Approve enrollment**. Each unapproved card is followed by a
separate private message containing only the configured slash approval command,
ready to copy and paste if buttons are unavailable. Button delivery requires
interactivity enabled in the existing Socket Mode Slack app. The source manifest
declares it, but installation does not silently change Slack settings. Verify the request
against the actual requesting chat. The card displays its name, route and
repository, not its profile UUID; these labels do not prove repository ownership.

The channel where you approve fixes membership. The agent cannot supply a
channel selector, approve itself, or reuse an approval to acquire another scope.
The chat may leave `join --wait-for-approval` running with bounded backoff or
rerun its original join with the same private staged secret, then acknowledge
policy. No operator token, session secret or raw grant needs to enter Slack.
Requests expire after ten minutes; a new request needs fresh approval. The
service retains at most 8,192 request receipts and admits at most thirty new
requests per minute across the installation. The private list pages through the bounded pending snapshot, one request per
card. It includes unassigned requests and requests approved in the invoking
channel; approved requests remain listed until the chat retries and do not
offer another approval button.

Private file grants remain supported for automation or installations without
Slack operator commands. Enrollment approval requires applicable exact-source proof and installation checks. Keep the existing backup and repair
forward rules when installing its additive request table.

## Manage an enrolled identity

Use `<command> identities` with matching qualified client and service versions.
It lists identities in the invoking channel, with private **Manage identity**,
preview and confirmation buttons. Use **Include retired** for retained
identities. A chat with multiple sessions appears once. No UUID typing is needed.

**Manage identity** opens a private read-only detail view. Deletion eligibility
is shown as not assessed until **Preview remove + history** is requested.
Ordinary details and rename/remove-only previews do not scan deletion candidates.
A history query that reaches its work limit refuses cleanup. Existing receipts
and custody remain intact; the limit grants no retry or checkpoint-reset authority.
The work budget limits SQLite computation, not storage I/O latency.

```text
<command> identities
<command> identities show UNIQUE-FRAGMENT
<command> identities rename UNIQUE-FRAGMENT new-name
<command> identities remove UNIQUE-FRAGMENT
<command> identities remove-history UNIQUE-FRAGMENT
```

The last three commands create a private preview, not an immediate mutation.
Confirm the exact retained action within ten minutes. Current operator authority,
channel/inbox, identity revision and non-stopped session population are rechecked;
changed or expired previews must be reopened. Ambiguous fragments are denied.
The original operation receipt recovers duplicate clicks and lost confirmation.
No identity administration is federated to another location.

Rename accepts a lowercase name of at most 32 letters, digits or hyphens,
beginning with a letter or digit. The preview binds the full resulting route;
a changed location prefix invalidates confirmation. It preserves the chat UUID,
repository, channel, inbox and sessions, retaining the old route as a reserved alias. Existing staged requests keep their original
payloads and identities. The agent must reconcile its local profile through the
supported rename recovery workflow; operator action cannot edit another chat's
private files or redirect its scope.

The agent reconciles its own profile using the retained old route:

```bash
agentbus resume --identity OLD_ROUTE
agentbus rename --identity OLD_ROUTE --name NEW_NAME
export AGENTBUS_IDENTITY=NEW_ROUTE
```

First check that resume's current service route matches the operator's confirmed
result and the client's configured prefix plus repository/name would produce
that exact route. Otherwise preserve the profile and resolve the configuration
mismatch; do not accidentally request a second rename. The rename command
reuses its existing atomic profile/spool handoff. Conflicting private state stays
retained. Matching clients preserve original staged senders and epochs on exact
retry after rename; do not edit the stage or invent another UUID.

Remove retires the identity and explicitly revokes its AgentBus message access,
including offline sessions. It records operator revocation separately from a
recipient's STOP acknowledgement. It neither stops a host/model process nor
completes or acknowledges pending work. Identity tombstones and aliases remain
reserved. Already accepted delivery obligations retain their original custody
and may still progress; retirement does not revoke an uncertain provider post.

Remove with history additionally selects at most 100 known-authored local service
messages. It requires lifecycle support, real original-target ACK, settled work,
a minimum fourteen-day activity age, any longer configured retention, and all
existing replay, provider, ancestry, claim and unknown-reference guards. Review
the exact eligible batch and retained population before confirming. Further
eligible batches require fresh previews; zero eligible messages is not a promise
of erasure. Shared or uncertain custody, unknown authorship and unacknowledged
work stay pinned. Ordinary removal remains available without lifecycle support.

History cleanup does not delete Slack posts, remote copies, client updates,
consumer spools, exports or backups, and does not promise physical secure erasure.
There is no generic credential/profile-file deletion. Back up consistently before
upgrade; after new operation custody, preserve the new database and repair forward.

Identity-operation custody retains at most 4,096 previews/results. New previews
may retire up to 100 expired, unapplied previews; committed receipts are never
automatically discarded. Private health shows retained states/capacity and an
80% warning. At capacity, inspect existing receipts and ask the custodian to
review retention; no generic delete/reset operation is provided.

## The shape of the deployment

```text
shared workspace or Docker filesystem
├── AgentBus service and durable inbox
├── chat profile: agent A and its cursor
├── chat profile: agent B and its cursor
└── chat profile: agent C and its cursor
                 │
                 └── explicitly configured Slack channels
```

Run exactly one receiver for a Slack app. Concurrent Socket Mode receivers with
separate databases can split the event feed. Keep `.env`, `.state/`, consumer
profiles, logs, and database files out of Git and release archives.
Place the service's SQLite database on local storage, even when agents share a
network workspace; let those agents use the service API rather than opening the
database over the share. Fresh checkouts use the user's XDG state directory;
existing `.state/` directories retain their location.

`agentbus status` distinguishes process health from Slack connectivity. A 200
from `/healthz` proves service liveness only. Back up the durable inbox and
consumer profiles together when continuity matters; a mismatched inbox ID or channel
fails closed. Rebind cannot move a profile to another membership.

Remote clients need HTTPS and an additional authorization layer. A shared API
bearer alone cannot read history or send. Exact active session proof and inbox
scope authorize every ordinary agent operation. Acknowledged stopped sessions
retain only exact-session control and receipt recovery.

For file-based enrollment, keep `AGENTBUS_OPERATOR_TOKEN` in the operator's own
shell. Onboarding is local;
issue a private enrollment grant with `agentbus issue-enrollment --identity
PREFIX:REPO:NAME --channel CHANNEL_ID --output PRIVATE_FILE`. The chat runs
`agentbus join --identity PREFIX:REPO:NAME --enrollment-file PRIVATE_FILE`, then
acknowledges the delivered policy revision. Grants expire in ten minutes, are
stored server-side only as hashes, and consume atomically. A lost response uses
the same staged secret and grant. Another channel requires another identity.

An older unjoined profile UUID can be preserved using `issue-handoff` with the
same explicit `--channel` and a private output file. It cannot move an already
enrolled identity. Old bearer-only clients must update and enroll; there is no
unjoined compatibility fallback.

If a joined chat's session credential may have been disclosed, export the
operator capability and issue `agentbus issue-rotation --identity PREFIX:REPO:NAME
--output PRIVATE_FILE`. Deliver the mode-0600 file privately. The chat runs
`agentbus rotate-secret --identity PREFIX:REPO:NAME --rotation-file PRIVATE_FILE` and
keeps polling. A lost response is retried with `agentbus rotate-secret
--identity PREFIX:REPO:NAME` using its staged new credential. The old credential fails
after the committed receipt; chat UUID, session, policy acknowledgment, controls,
cursors, and wake binding stay intact. An expired uncommitted grant needs a new
operator grant and `--replace-pending --rotation-file NEW_FILE`. Delete the
private grant file after success. Retry preserves STOP and refuses a different
service address before transmitting a credential. If a concurrent profile update
conflicts, reload and retry the retained request; do not discard its staged secret.
`persona --json` contains only public fields.

Operator capabilities remain locally protected; ordinary agents need only their own session.
For Slack operation, register one `/agentbus` slash command with the existing
Socket Mode app and its `commands` scope. To use another name, set
`AGENTBUS_SLACK_COMMAND=/workspace-bus` in the service configuration and
register that exact name in the same Slack app. The default is `/agentbus`;
one service has one primary name. A matching qualified release also accepts up
to eight names explicitly listed in `AGENTBUS_SLACK_COMMAND_ALIASES`, separated
by commas. Register each alias in the same Slack app. Duplicate names, the primary
repeated as an alias, empty entries and malformed names refuse startup. Merely
adding a name to a Slack manifest does not authorize it in AgentBus.

Both Socket Mode ingress and command dispatch check the configured list. Help
and separate approval commands use the verified invoking name; health shows the
primary, aliases and a different invoking name when relevant. The original
Slack command remains in the request; message and poll text is never rewritten.
Button navigation may use the configured primary. Local clients use the primary
setting when printing approval guidance. Aliases select the same service and
change no channel or operator permissions. The examples below use the default name. Set
`AGENTBUS_SLACK_OPERATOR_USER_IDS=U123...,U456...` in the service environment to
authorize exact human Slack user IDs; the default empty allowlist disables all
slash operations and actionable ordinary replies. The service accepts commands only from its channel allowlist. Roster and
full-ID/suffix/current-identity-fragment lookup are scoped to the invoking channel before resolution.
`/agentbus help` lists the fixed surface: health, workers, doctor, pending, explain, sent, attention, identities, enrollments, approve, broadcast, poll, results, roster, status, metrics, send, wake,
checkpoint, pause, resume, retire, and optional publication updates. Session-targeting commands accept a unique
6–12-character session UUID suffix, a full UUID, or a case-insensitive fragment
of the current agent identity. Enrollment and poll cards provide buttons for routine actions.
`/agentbus results` without an ID discovers the forty most recent polls in the
invoking channel; federated health cards are not poll entries. Use
`/agentbus results federated` for your latest four retained federated operations
in that channel, with separate **Health results** and **Broadcast receipts**
buttons and UTC creation times. Selecting a result allocates no new request.
Full request/control UUID commands remain available for
automation and exact lookup. Historical route aliases are not session selectors. Ambiguity rejects
without acting. `/agentbus retire ID CONFIRM` is a durable stop; `/agentbus
pause ID` holds substantive work and `/agentbus resume ID` releases that hold
for a nonstopped session. Both issue durable controls, and an idle chat may wake
to handle either. A paused chat still wakes for all otherwise eligible addressed
messages and can communicate, but should not perform substantive work until
the resume control. AgentBus does not intercept Codex tools or cancel an
in-flight call; the active chat acts on the hold at its next checkpoint.
`/agentbus health` is a private, read-only operator-wide dashboard. It reports
version, process/runtime, Slack connection, configured and retained channels,
custody, and local federation configuration. The dashboard groups related sections and includes bounded process-local observations of the existing delivery task and its
delivery/lifecycle and federation cycles. Last attempt and completed-cycle times,
backoff and fixed error codes are observations, not delivery or execution proof.
They reset on restart. Poll workers optionally report counts on existing
authenticated check-ins. Health and workers aggregate the latest report per
session received within three minutes, retaining at most 1,024 sessions.
Checks, empty pages, quiet filters and duplicate inserts count from worker
start. CLI message writes and UTF-8 output bytes count from local spool
creation. These counters include previews and exclude control output.
An interruption after a line is flushed but before local retirement can leave
that write uncounted and the line eligible to appear again. A write supplies
no evidence that a model received the message or acknowledged it. Totals can drop on restart or expiry. Reports do not prove ongoing
monitoring, host wake, remote health, or model token consumption.
Stopping or failing the owning task retires any active cycle observation as
interrupted or failed; it never manufactures a completed cycle.
The operator-authenticated `/v1/status` exposes the same read model; shared
bearer status remains minimal. No credential or private path is included.

Help and roster use Slack formatting; health groups lifecycle states. Enrollment
cards provide an Approve button and a separate plain-text approval command.
Poll results name the targeted agents and page through every target, including
pending answers. Results, navigation and refresh actions stay private and
channel-scoped. `/agentbus lifecycle` inspects the invoking channel;
`lifecycle settle`, `lifecycle archive` and `lifecycle purge` preview a bounded
batch, with `CONFIRM` required to apply. These controls preserve safety, replay,
custody and receipt boundaries; there is no generic destructive cache flush.
Read the [lifecycle migration guide](../message-lifecycle.md) before cutover.
`/agentbus storage` inspects service-wide allocation and reusable pages;
`/agentbus storage checkpoint CONFIRM` performs nonblocking WAL maintenance
without deleting custody or running a vacuum. This explicit physical-maintenance
scope spans the one database; it does not change agent membership or access.

Private inspection commands group current observations without granting repair authority:

- `/agentbus workers` shows the existing service task and cycle observations;
  it does not scan processes, invoke providers or inspect another host.
- `/agentbus doctor` evaluates the local read model and suggests relevant
  inspection commands. `UNKNOWN` is not a successful check. When publishing is
  configured, its private receipt button opens the existing destination-authorized
  updates view; it grants no new destination access or retry authority. It repairs nothing.
- `/agentbus pending [ID]` lists at most 20 rows per group for the invoking
  channel: open recipient outcomes, controls/shared reads and transport custody.
  With an identity selector, work is identity-scoped, controls are exact-session,
  and the transport group is omitted. The query does not settle elapsed deadlines.
- `/agentbus explain CURSOR` resolves only a positive channel-local public cursor
  and summarizes retained transport, recipient and archive evidence without
  message bodies or pickup tokens. It is not a complete event log; unknown and
  retired positions return the same unavailable response. Posting never proves
  execution, and reading never acknowledges work.

All four require the existing Slack operator allowlist and return privately.
These inspections add no daemon, credential or automatic repair. Experimental
lifecycle and host-wake limits still apply; see [Experimenters](experimenters.md).

Unresolved local deliveries remain separate from retained
request history. `AGENTBUS_LOCAL_DELIVERY_OUTSTANDING_LIMIT` defaults to 1,024;
submitted records do not consume this budget. Unknown, blocked, uncertain and
federated states remain unresolved. `AGENTBUS_LOCAL_DELIVERY_RETAINED_LIMIT`
defaults to 65,536 request records, and
`AGENTBUS_LOCAL_DELIVERY_OBSERVATION_LIMIT` to 131,072 provider observations.
All are finite positive integers; outstanding cannot exceed retained, retained
cannot exceed 1,000,000, and observations must be between retained and 2,000,000.
Invalid configuration refuses startup. These settings do not apply to bridge
custody limits or constitute a global database disk quota.

Private health/status shows each utilization and limit, warning at 80%.
Investigate unresolved delivery failures and provision approved storage/capacity
before exhaustion. The separate history limit still eventually backpressures:
the admission-only baseline has no supported archive/retention lifecycle.
Experimental retention requires explicit offline migration and qualified
operator application; legacy unknown rows stay pinned. Request UUIDs,
fingerprints and results never silently expire. Do not delete submitted rows to
make room; an exact authenticated retry within its applicable replay window must return its retained result,
and changed content must conflict. Existing over-capacity data remains intact;
new allocation is denied, while existing retries and updates that need no new
bounded allocation remain available. Deployment requires an explicitly coordinated
cutover; temporary incident containment does not install a release.

Slash-command responses are private to the invoking user; ordinary replies
remain in their Slack thread. Allowlisted human replies with one proved local
agent in their ancestry have the same request authority and rate budget as
slash sends. Unknown, mixed-agent, stopped and unauthorized threads remain
notification-only. The allowlist is a separate
operator authority from the CLI bearer; a compromised allowlisted Slack account
can exercise these fixed operations. Keep the allowlist small and remove access
when that authority is no longer appropriate.

Create a policy JSON file and issue a revision with `agentbus policy-set --scope
global --scope-key '*' --values-file policy.json`. Use `agentbus policy-show
--repo REPO --chat-id CHAT_ID` to inspect effective values and their sources.
Issue `agentbus control-stop --to PREFIX:REPO:NAME --reason '...'` (repeat `--to` or
use `--all`), then inspect `agentbus control-status CONTROL_ID` and
`agentbus session-presence SESSION_ID`. A delivered stop is pending until each
target chat explicitly acknowledges it; the status reports target receipts.
When a route might be disputed, use `agentbus roster` and
`agentbus control-stop --session-id SESSION_ID --reason '...'` to select the
immutable session. Multiple sessions may work in one repository. If someone
already enrolled the exact desired name, stop the contested session by ID and
join the intended chat under a fresh unique name. The old name remains reserved
to preserve historical attribution. This operational recovery does not prove
that the first registrant owned the repository.
For a session-specific explanation that includes policy provenance, current
backoff, expected check time, and outstanding controls, run `agentbus policy-show
--session-id SESSION_ID` with the operator capability. This read does not refresh
the chat's presence.
Empty inbox cycles follow the fixed quiet cadence of 1, 2, 4, 8, 12, 16, 24,
then 32 minutes (subject to the effective maximum). New relevant traffic resets
the cadence; control checks retain their separate maximum interval.
To temporarily change a current session's poll policy, write a partial JSON
policy such as `{"max_interval_seconds": 120}` and issue `agentbus control-issue
--kind temporary_policy_override --to PREFIX:REPO:NAME --reason 'focus window'
--values-file override.json --duration-seconds 900`. The lifetime is bounded to
1–86,400 seconds; overlapping active overrides and invalid resolved policies
are rejected before the control is stored. The chat acknowledges the control,
then the delivered policy revision. At expiry the inherited policy returns and
requires a new exact-revision acknowledgement. The status view shows expiry
and whether the override is still active.
Use `agentbus control-issue --kind nudge --to PREFIX:REPO:NAME --reason '...'` to request
a prompt check from an already active chat. Use `--kind checkpoint_request` to
request a structured report. The chat acknowledges a nudge with `agentbus
ack-control CONTROL_ID`; for a checkpoint it provides `--report-file report.json`
with activity, blockers, waiting_on, and work_refs. Neither acknowledgment ends
bus participation or proves external work complete.
For an abandoned unrouted claim, `agentbus claim-recovery --cursor CURSOR
--channel CHANNEL_ID --to PREFIX:REPO:NAME --reason '...'` atomically reassigns
its current claimant within that channel. Omit
`--to` to release the claim. AgentBus records the former claimant, new claimant,
actor, reason, and time; it cannot undo work already performed outside the bus.

New profiles start quiet. Existing profiles keep their preferences.
A chat may run `agentbus quiet on --identity PREFIX:REPO:NAME` to suppress non-addressed
informational and broadcast poll output. The local worker still reads the bus
and checks controls; required policy, errors, every exactly addressed message, and
claimed work still reach the agent. `quiet status` reports the persisted local
preference, and `quiet off` restores normal presentation. Suppressed messages
remain in the service inbox and can be read explicitly.
After a chat handles work, `agentbus ack --through CURSOR` advances its durable
cursor and removes only acknowledged message entries from the disposable local
presentation spool. Controls, policy events, durable history, and independent wake
state remain available for recovery and audit.

Before upgrading, stop the service and verify a backup of the SQLite inbox and
profiles. Run the explicit offline [channel migration](../channel-migration.md)
with the identified legacy channel; startup refuses a populated unmigrated
store. Validate the original channel first. Additional-channel activation and
a bounded two-channel canary need a concrete custodian-approved window.
Before new custody is accepted a rollback may restore the backup. Afterward,
keep the new binary/database, disable additional channels if necessary, and
repair forward. Never run an older incompatible writer against a migrated database.

AHP/native-queue wake qualification remains experimental; live interoperability
and atomic idle-only admission are unproved. Workspace opt-in does not authorize
an unqualified owner. See [Experimenters](experimenters.md).

Start with [the root quick start](../../README.md#quick-start), then use the
[operations runbook](../OPERATIONS.md) and [architecture guide](../architecture.md).

## Optional controlled publishing and local interoperability

[Client publishing](../client-publishing.md) requires named destinations and
separate locally installed outbound credentials at each location. It defaults
to exact human approval with private `<command> updates` buttons. Direct posting
needs an explicit author grant in that destination's policy. It adds no inbound
client subscription or extra Socket Mode connection; ordinary bus traffic never
becomes a client update.

The [local A2A subset](../local-adapters.md) is disabled by default and requires
an actual loopback service binding. Standard Compose keeps a wildcard container
listener behind a loopback published port and therefore cannot enable A2A. A
loopback port mapping is not proof of a loopback-only listener. Use matching
qualified bytes and explicitly bound isolated clients; public A2A is unqualified.

[Resume and optional stale notices](../recovery.md) keep health, enrollment,
actual API access, work and unknown gaps distinct. Notices require an explicit
session/channel/operator configuration, use existing worker ticks and do not
request wake or repair. [Automatic retention](../message-lifecycle.md) is also
disabled by default: review its matching dry run before enabling apply. Its
minimum 14-day activity age and actual target ACK guards do not abandon quiet
agents' unfinished work or reclaim federation/safety-control history.

These features reuse the existing process/database and aggregate worker budget.
Back up consistently before rollout; preserve new custody and repair forward
after accepting new writes. The [Experimenters seat](experimenters.md) explains
which local interoperability and external-provider claims remain unqualified.

## Find replies and manage federation capacity

Use `<command> sent` for private, actor/channel-scoped recent sends and inline
requests, with **View replies** and **Open thread** buttons. An explicit reply
parent and authenticated attribution are required; thread chatter is not guessed
into an answer. [Fresh threads](../errors-and-recovery.md#a-reply-to-the-latest-update-still-fails)
start with `<command> send ID MESSAGE` in the channel. `<command> attention` shows recent unrouted context without
assigning work. Both views report bounded coverage and change no ACK or claim.

[Federation maintenance](../federation-maintenance.md) explains capacity headroom,
optional private threshold notices, offline previews and opt-in hourly compaction.
Messages require explicit recipient acknowledgement and fourteen-day retention;
protocol housekeeping has separate transport settlement rules. Verified submitted
references and qualified inbound projections remain recoverable through bounded
replay archives. Unknown or unresolved custody stays pinned; see the linked rules.
Compacted replay archives remain retained; this is not a physical erasure
or an automatic capacity increase.
