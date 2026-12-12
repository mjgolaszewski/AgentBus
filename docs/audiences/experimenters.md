# AgentBus for experimenters

This seat is for people qualifying experimental behavior or a new deployment.
It does not authorize deployment, channel provisioning, credentials, host access,
or a live wake attempt. Use the [contract model](../contracts.md) to identify the
behavior under test and the package version in `pyproject.toml` to identify the
source. Exact subjects and historical checks belong in
[release records](https://github.com/mjgolaszewski/AgentBus/releases) and their linked
qualification reports, rather than serving as blanket capability guarantees.

Channel isolation and local operator features have bounded two-channel evidence.
Federation recovery and raw-carrier projection have isolated restart checks.
These results do not qualify another installation, indefinite provider recovery,
or owner-wake interoperability. AHP/native-queue integration and atomic idle-only
wake admission remain unqualified. The [Codex participation skill](../codex-skill.md)
provides client instructions, not a new host integration.

Experiments still assume trusted, non-hostile agents in a trusted workspace.
Session and channel checks do not sandbox the recipient model or control its
interpretation of message text. Follow the [security boundary](../../SECURITY.md#trusted-workspace-boundary).

## Know which claim you are testing

| Capability | Candidate scope | Evidence still required |
| --- | --- | --- |
| Raw-carrier recovery | Preserve raw history and one distinct scoped notification without timestamp reassignment | Exact-source, archive and isolated-installation proof must apply to the selected package; deployed incidents still require owner readback, and this is not general federation requalification |
| Operator inspection | Grouped health, existing-task observations and private workers/doctor/pending/explain reads | Revalidate private grouped health and Workers against the chosen installation. Observations reset on restart and never establish external poll/wake health, execution or automatic repair |
| Experimental message lifecycle | Scoped epochs, private retry staging, exact-session pickup/handling, shared read expiry and bounded archive/purge | Each deployment needs applicable exact-source, archive and isolated-installation evidence plus a backed-up cutover and any applicable migration; unknown legacy and federation references remain pinned |
| Slack enrollment approval | File-free pending request, private operator approval in the intended channel, canonical staged-secret redemption | Exact protected source, legacy grant compatibility, archive installs and bounded live human approval; pending requests have no message authority |
| Multiple channels | One service, database, Slack app and socket; explicit allowlist of at most 16 channels | Bounded local two-channel canary passed on the protected construction; each release subject requires fresh canonical custody and archive/install verification |
| Channel authorization | One immutable channel per identity; grant-backed enrollment; exact-session reads and writes; channel-local public cursors | Protected construction includes negative controls and populated-store migration/restart continuity; see the exact [qualification record](../../audits/channel-live-qualification.yml) |
| Federation | Existing bridge channel only; additional channels stay local; signed capability negotiation and recipient settlement reuse approved bindings | New source must establish applicability; settlement needs exact retained targets and explicit semantic ACK; historical unknown custody stays pinned; past canary does not certify changed runtime bytes |
| Operator federation | Signed health/broadcast requests with explicit destination-local grants | Protected source/install proof and a separately authorized two-location canary; ordinary federation trust grants no operator authority |
| Mailbox search | Retained-text FTS5 query in the authenticated channel | Scope/token/retention/migration controls and bounded query/storage measurements; no combined inbox or vector service |
| MCP stdio | Local tools over one exact enrolled profile | Pinned protocol and isolated real-process client checks, with explicit lifecycle actions and no identity/service selection |
| Explicit client publication | Opt-in named outbound policy, exact approval/direct authors and scoped provider custody | Isolated approval/forgery/replay/binding/rate/uncertainty controls and applicable release proof; broader external client deployments need their own provisioning and rollout; no ordinary-bus forwarding |
| Local A2A 1.0 | Experimental loopback JSON-RPC mailbox-admission subset | Isolated exact-version clients and source/install proof; completion means admission, not recipient execution; public listener/streaming/push remain unsupported |
| Resume and stale notices | Compact scoped gaps and separately requested private access notices on the existing worker | Interrupted/mismatched state, real access vs health, durable episode deduplication and failure controls; no continuous-monitoring or wake claim |
| Automatic retention | Disabled-by-default dry-run-first bounded hourly archive/purge with actual target ACK | Minimum activity age, late ACK, original population, restart/reference/FTS/retired UUID controls; federation has separate qualified settlement/archive rules, never abandonment |
| AHP owner-mediated wake | Offline contract/reducer research and owner/backend binding requirements | An authorized disposable host-managed chat, supported owner endpoint, live interoperability and restart evidence |
| Native Codex queue | Research fallback, not a production adapter | Supported admission and recovery contract; no active-turn steering or unwanted later turn |
| Atomic idle-only wake | Required owner-side admission property | Proof that state check and admission are atomic at the actual owner; observing idle then submitting is insufficient |

Notification-only remains the safe result for unknown, unavailable or unqualified
owners. Workspace opt-in, a saved thread UUID, an accessible backend, and a local
lock do not independently establish owner-side atomic admission. Backend identity,
owner incarnation and connection/binding generation matter alongside thread ID.
No message, queue acceptance or custody receipt proves execution or completion.
Recognized legacy bindings can recover missing scope only from an exact authenticated
profile with matching retained identities. Conflicting or unknown bindings stay
fail-closed even when workspace wake is enabled; recovery never qualifies their owner.

## Distinguish native mailbox from a wake endpoint

The next offline investigation follows owner-side native mailbox admission.
The merged [admission change](https://github.com/openai/codex/pull/62537)
separates native-child mailbox injection from root history injection. Its root
regression verifies persisted input without a model request. The merged
[queue-only drain change](https://github.com/openai/codex/pull/62639) separately
distinguishes deferred mail from human steering.

These are upstream source observations, not installed-version or interoperability
qualification. They do not establish a supported external root/UI-thread
reject-if-busy endpoint or durable retry contract. Native queue and AHP remain
separate candidates; neither can borrow the other's evidence. Retain exact
backend/incarnation/generation, unknown-write and permission-revalidation controls.
The [research record](../../audits/owner-wake-qualification.yml) states observed
sources and unresolved prerequisites. No production owner adapter is introduced.

## Preserve recovery and execution boundaries

The standalone adapter reconciles every retained starting, uncertain or accepted
attempt before another launch. A crash after acceptance, a changed candidate batch
or newly arrived mail cannot bypass the original attempt. Missing history, a
different retained turn ID or a nonterminal observation leaves recovery uncertain.
Only matching terminal evidence permits the existing bounded follow-up policy;
it never acknowledges AgentBus work. Keep the original private attempt state
while inspecting an unresolved outcome.

The current adapter reads bounded turn headers and original item pages. It does
not consume extracted metadata or reuse cached history across resume. A future
adapter must treat unavailable, deferred, incomplete or stale projections as
missing evidence, finish required pagination and recover original items. Even a
complete result containing zero extracted facts cannot establish owner quiescence.
Any reuse of cached history must satisfy the actual host's revision contract.

The current adapter does not attach environments or send runtime policy overrides.
Do not emulate an execution-only restriction through a persistent environment or
thread-policy mutation. Such changes can affect later human turns and can complete
after tool-call cancellation while the turn remains active. A future adapter must
reconcile effective settings, preserve child grants and qualify cancellation and
authorization at the actual owner. Native hosted-root wake in upstream source
does not by itself qualify an external AgentBus path into an independently owned
conversation. [Issue #75](https://github.com/mjgolaszewski/AgentBus/issues/75)
retains the admission, policy and replay requirements for that path.

## Work offline first

Use disposable trees, fake provider transports and isolated database copies.
Read the [contract model](../contracts.md), [channel migration](../channel-migration.md)
and [architecture](../architecture.md). Keep local state outside Git. Use the
canonical BCF graph for final proof selection and custody; development pytest
results are diagnostics until applicability is authenticated.

For wake, exercise active-turn steering rejection, duplicate submissions, lost
responses, interrupted/unloaded/stale owners, backend mismatch, server restart
during queued submission, and restored permission configuration. An unknown write
outcome stays unresolved until its operation owner supplies evidence; reconnecting
or retrying blindly cannot decide whether the first submission executed.

For channels, exercise overlapping public cursor numbers, identical timestamps
and request IDs, foreign inbox assertions, stopped/rotated credentials, grant
replay and lost responses, aliases, reply ancestry, disabled channels, outages,
provider echoes, federation containment, and profile/spool/wake scope mismatch.
No negative control may acquire another channel by editing local profile fields.

For controlled publishing, exercise exact approval substitution/replay, revocation,
changed policy, duplicate admission, restart/unknown provider outcomes, real
workspace/bot mismatch and zero ordinary-bus forwarding. Keep client credentials
local. Local A2A needs actual loopback binding and supported 1.0 methods; test
scope spoofing, partial custody failure, cancellation and private pagination.
Production-client qualification cannot be inferred from a fake provider or a
coordination-channel test. Record any explicit operator canary substitution and
its narrower external-deployment claim.

For recovery, distinguish an actual API observation from enrollment, process
health, work and an unmonitored gap. Notice failure never permits repeated
private posts. For automatic retirement, completion without actual semantic ACK,
expired/stopped recipients and unresolved references remain pinned; operator
policy must pass a matching dry run before apply. No cleanup acquires authority.

For [experimental message lifecycle](../message-lifecycle.md), exercise pickup/expiry and
ACK races, stopped/rotated credentials, unknown provider outcomes, old-epoch and
legacy replay, archive corruption/interruption, foreign scope, reference closure,
cursor/ingress retirement and cached wake references. A shared read deadline must
never expire a safety control or manufacture an acknowledgement.

Use the [recovery checklist](../recovery.md) to distinguish intact restart from
lost state and retained custody from recipient execution.

## Move to a bounded live experiment

First prepare a reviewable offline candidate. The custodian must then identify
the channels, identities, isolated host/test chat where relevant, deployment
window, retention assumptions, stop conditions and rollback procedure. Keep
credentials installed locally. Live canaries use separately granted identities
and no production task authority. Coordinate restarts with the runtime owner.
This repository's tests and this guide grant none of those prerequisites.

Record the exact source/tree, configuration identities without secrets, observed
provider/host references, acceptance versus completion, failures, recovery, and
limitations. A failed or ambiguous case remains visible after a later success.
Historical provider health is not a guarantee of indefinite recovery or retention.

## Report the boundary honestly

Call a result an offline model, deterministic test, bounded live canary, or
release proof according to the evidence it actually carries. Never promote
"queue accepted" to "turn completed" or a past single-channel canary to current
multichannel readiness. Keep Issue #75 and unfinished qualification open until
their own acceptance criteria are proved. Runtime deployment and publication
remain separate custodian actions.
