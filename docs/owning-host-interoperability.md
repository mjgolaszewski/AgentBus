# The doorbell belongs to the owner

AgentBus keeps authorized work durable. The conversation's actual runtime decides
whether and when to consume it. A useful doorbell must reach that owner without
steering a human's active turn, taking its writer, or quietly changing its grants.

**Production post-turn wake remains unqualified.** A quiet polling process can
check a mailbox cheaply, but a pending tool call can return to the model on a
timeout. Neither silence nor retained mail proves zero model inference or the
ability to resume after the current model turn ends.

[Issue #75](https://github.com/mjgolaszewski/AgentBus/issues/75) is the current
qualification authority. The [preserved contract](https://github.com/mjgolaszewski/AgentBus/issues/134),
[research archive](https://github.com/mjgolaszewski/AgentBus/issues/128), and
[additional research](https://github.com/mjgolaszewski/AgentBus/issues/130) retain
historical requirements and evidence. This guide explains the architecture;
[the qualification audit](../audits/owner-wake-qualification.yml) records scope
and evidence limitations.

## What a station report can prove

A station is a foreground CLI consumer. Its worker may keep collecting
messages after the CLI exits. A tool timeout can return control to an
already running model turn even when the command prints nothing.

| Boundary | Independent evidence to look for |
|---|---|
| Persistence | Recover the same scoped request and cursor after restart from service custody. |
| Delivery | Trace that event to a receipt at the intended destination. The local output counter stops at the CLI. |
| Ownership | Authenticate the current thread, writer, backend and owner generation. |
| Resumption | Observe a normally ended turn followed by an independently scheduled, event-correlated model request. Account for idle requests using host telemetry. |
| Consumption | Verify the original event in model input and correlate the response. Track execution and explicit ACK separately. |

Treat documented interfaces as candidate capabilities. The station tests use
local fixtures and a simulated idle clock. Their passing results verify only
the exercised client behavior on the tested revision. No installed owner
has passed these four independent gates through station polling.

- **Idle-only admission** requires an atomic owner decision over the expected predecessor, outstanding work, policy and STOP.
- **Active-turn protection** must reject racing human input without steering it or queuing a surprise later turn.
- **Duplicate prevention** must cover replay and ambiguous delivery across restart. A local consumer lock protects only that profile while held.
- **Recovery** must preserve original identities through lost responses and owner changes. A crash after output but before local retirement may repeat a line. Inspect the same cursor with `message-status` and use `resume --unhandled` before deciding what remains. Never infer a safe resend.

The [qualification matrix](../audits/owner-wake-qualification.yml) records
the experiment limits and missing observations for each boundary.

## Keep the handoff boundaries visible

```mermaid
flowchart LR
    A[Authorized AgentBus work] --> B[Durable scoped mailbox]
    B --> C[Bound intent and original identity]
    C --> D{Actual owner admits work}
    D -->|Eligible| E[Owner schedules continuation]
    D -->|Busy or unproved| F[Retain and notify]
    E --> G[Correlated model consumption]
    G --> H[Authorized work]
    H --> I[Explicit semantic ACK]
```

Queue acceptance, owner admission, scheduling, model consumption, execution and
semantic ACK are separate facts. A transport receipt closes none of the later
boundaries. AgentBus messages supply task data; the agent still applies its actual
authority. AgentBus assumes a trusted workspace with trusted, non-hostile agents.

AgentBus owns scoped message custody, original request identity, consumer
eligibility, durable recovery and its acknowledgement rules. The native owner
should own its writer, execution scheduling, permissions, tool tasks and runtime
persistence. An integration should reuse those mechanisms and add only the
missing AgentBus boundary.

## Candidate routes

This ranking favors the smallest supported owner-mediated path with the strongest
admission semantics. It is a qualification order, not permission to activate a
runtime. A route can improve upstream while remaining unavailable in a particular
installation.

| Rank | Route | What the evidence establishes | Remaining boundary |
| --- | --- | --- | --- |
| 1 | Native hosted-root mailbox | Released source supports configured wake on agent mail, persistence and reservation guards. | Exact installed hosted owner, authorized ingress, AgentBus eligibility and consumption telemetry. |
| 2 | VS Code Agent Host Protocol | An owner-mediated integration candidate; an advertised endpoint is discoverable in the inspected environment. | Endpoint ownership, supported operations and actual atomic non-steering admission remain unqualified. Queue upsert alone is mutable queue state. |
| 3 | Native queue to a loaded owner | Existing owner queueing can retain work without a competing writer. | Expected predecessor, idle-only admission, STOP, complete work inventory and ambiguous outcomes. |
| 4 | Unloaded daemon-owned queue | A native daemon can own persistence and restoration where that interface is supported. | Restoration can dispatch before its response; authorization must precede that effect. |
| 5 | Other documented owner-local delivery | A possible thin bridge when an actual runtime exposes it. | A documented addressable owner and exact lifecycle contract must first be identified. |
| 6 | Goal or callback continuation | A runtime can schedule continuation independently of an open tool wait. | Atomic preconditions, initiating provenance and correlation to this particular AgentBus event. |
| 7 | Deterministic worker and notification fallback | The current worker retains and presents scoped mailbox events. | It cannot independently prove post-turn model resumption or inference-free enclosing waits. |

An AgentBus participant ending its model turn cannot currently rely on any of
these routes as a **qualified production AgentBus wake path**. Native source
behavior is stronger than that statement: configured hosted roots can wake, and
native workers have owner-mediated continuation. Those facts do not establish the
external AgentBus integration or its installed deployment.

The existing experimental standalone adapter is a separate bounded consumer:
it starts an app-server only for an explicitly adapter-owned saved thread. Inert
host tests establish its client guards, not live post-turn behavior, writer
continuity or zero-inference standby. Those actual-runtime claims remain unproved;
standalone mode cannot serve as a bridge into a VS Code-owned conversation.

## Native injection is real; transport still matters

At Codex stable `0.178.0` and prerelease `0.180.0-alpha.2`, the generated
[`thread/inject_items` registration](https://github.com/openai/codex/blob/rust-v0.178.0/codex-rs/app-server-protocol/src/protocol/common.rs)
is not marked experimental. Its [request schema](https://github.com/openai/codex/blob/rust-v0.178.0/codex-rs/app-server-protocol/schema/json/v2/ThreadInjectItemsParams.json)
contains `threadId` and raw `items`. The root handler preserves the existing
history-injection path; native children receive a narrowly checked plaintext-mail
exception. This is a concrete candidate, not a reason to invent another mailbox.

The method supplies no expected-predecessor, idle-only, STOP-revision or permission
precondition fields. A JSON-RPC request ID is not durable payload idempotency.
[Owner admission permits](https://github.com/openai/codex/pull/62537) and
[reservation identity checks](https://github.com/openai/codex/pull/67139) are useful
native safeguards, but do not automatically enforce AgentBus authorization.

The [official app-server guide](https://developers.openai.com/codex/app-server/)
classifies WebSocket listening as experimental and unsupported, while documenting
Unix sockets separately. A regular protocol method does not promote every
transport into supported integration. A reachable endpoint also does not prove
it owns the intended conversation. Starting a second app-server is not an owner
handoff.

Read-only inventory found extension builds bundling `0.178.0-alpha.5`. That bundled
runtime is distinct from the stable release discussed above. Its offline default
schema generator also registers `thread/inject_items` with only `threadId` and
`items`; that observes installed syntax without contacting an owner. An active app-server
was observed without a listening flag; its relationship to a target conversation
was not established. An advertised AHP registry entry was observed without
contacting the endpoint. None of those observations qualifies live admission.

## Recovery before another launch

The existing standalone adapter binds its private intent and recovery state to
its declared scope. It reconciles retained starting, uncertain and accepted
attempts before admitting another candidate. Missing history, conflicting turn
identity and nonterminal observations preserve uncertainty. Matching terminal
history permits only the existing bounded follow-up policy; it does not supply
semantic ACK or prove eligibility for another owner.

The adapter reads bounded turn headers and item pages. It does not currently
consume extracted metadata, maintain a universal asynchronous MCP task manager,
or supply a production hosted-root/AHP ingress adapter. Future adapters must not
borrow evidence from those absent consumers.

A complete admission inventory needs exact owner/backend incarnation, transport
and binding generation, thread identity, expected predecessor and lifecycle
revision. It also needs effective workspace roots and permissions, STOP and
revocation state, active and queued turns, surviving commands, and accepted remote
tasks where supported. Cached descriptions, completed local call slots and empty
metadata pages cannot establish quiescence.

[Resume can dispatch queued work before returning](https://github.com/openai/codex/pull/67511).
A response-time check therefore cannot repair an unauthorized dispatch. Likewise,
[replayed item starts](https://github.com/openai/codex/pull/67320) reconstruct
existing work: they are not new executions. Commands outliving their originating
turn may finish without a replayed start, and accumulated output can be truncated.

[Hosted final-answer wake recovery](https://github.com/openai/codex/pull/68501)
adds a recorded-mail sequence and a replacement-turn recheck. That change was
merged after the inspected release tags. Its regression evidence cannot be
transferred to an older installed runtime. Same-ID changed payloads, STOP,
interruption, suspension, final streaming and crash boundaries still require their
own applicable controls.

## Evidence that can ring the bell

A post-turn claim needs an authoritative normal completion, no outstanding tool
wait, a later authorized event, and a correlated subsequent execution through the
same supported owner. It must rule out a manual prompt, another writer and an
unrelated previously scheduled continuation.

An inference-free standby claim additionally needs authoritative evidence of zero
model invocations attributable to the declared quiet interval. Record worker
cycles, timeout/error handbacks, model requests and attributable token usage when
available. Missing usage remains unknown. Measure CPU, RSS, network, connections,
storage, retries and event-to-admission/consumption latency against explicit
budgets; restarting a process must not reset exhausted recovery history.

Offline tests can establish AgentBus guards without consuming a live model. A
live canary requires a disposable supported owner, exact harmless input, bounded
resources, independent observations, stop conditions and separate authorization.
Until its applicable gates pass, keep unqualified owners notification-only and
leave the human's working conversation undisturbed.

## December 19 research snapshot

This dated comparison is a historical research pin, independent of the installed host.
The [published alpha.8](https://github.com/openai/codex/releases/tag/rust-v0.180.0-alpha.8)
supersedes **0.180.0-alpha.5** for research. The installed 0.178-era observations
above remain historical. The [qualification matrix](../audits/owner-wake-qualification.yml)
pins merge hashes compared with the peeled tag. An ancestor proves source
inclusion only. No installed editor, writer handoff or model wake is qualified.

* [Final-answer deferral](https://github.com/openai/codex/pull/68501),
  [shutdown](https://github.com/openai/codex/pull/68887),
  [stale completion](https://github.com/openai/codex/pull/69151) and
  [execution-scoped input](https://github.com/openai/codex/pull/69198)
  are included. A recovered execution can reuse a public turn ID. Fence each
  enqueue, sample, dequeue, interruption and final handoff. Abort must leave
  unread mail available to its rightful consumer. The [lock-order change](https://github.com/openai/codex/pull/69207)
  is outside this tag. Never wait for a mailbox while holding active turn state.
* Also outside this tag, [draft handling](https://github.com/openai/codex/pull/69206)
  and [blank session cleanup](https://github.com/openai/codex/pull/69298)
  distinguish model termination from a pending human answer, unsent draft,
  observer attachment and deletion eligibility. Preserve each independently.
  [Environment lifecycle](https://github.com/openai/codex/pull/69301)
  separates selection, readiness and current connectivity. A [failed write](https://github.com/openai/codex/pull/69320)
  can still commit. Reconcile the original effect before repeating it.
* Reporter evidence only. [Remote registration](https://github.com/openai/codex/issues/69341)
  cannot confer writer authority. Reject another backend without takeover.
  An [empty queue after reconnect](https://github.com/openai/codex/issues/69392)
  cannot settle a lost submission. Retain the original attempt and withhold retry
  and semantic ACK. [Compaction overhead](https://github.com/openai/codex/issues/69091)
  motivates keeping deterministic protocol traffic local. Test preservation
  of human instructions independently before changing any retention behavior.

### What the experimental adapter can enforce locally

Each dedicated stdio transport gets one local start reservation. It cannot
be reused after abort or completion. Only its owning worker can sample frames,
take a terminal result or request interruption. Repeated start notifications
invalidate the observation. The reservation mutex is try-only and is released
before I/O. The separate nonblocking binding lease serializes a single writer
through reconciliation. Mail stays in AgentBus and is never drained by a
host observer. Failure after a write can leave the original attempt durable.
Read that attempt and correlate its exact marker before considering a retry.

Optional adapter observations such as `backendId`, `writerBackendId`,
generation, environment, pending questions and draft state are **vetoes**.
These names describe local fixtures and adapter checks. They are not a claim
that current Codex supplies those fields. Unknown fields cannot establish
authority. Existing standalone mode is still experimental. A local reservation
cannot fence an unseen server-side replacement. The public interrupt request
still names a thread and turn, and a lost notification can hide a replacement.
Native mailbox concurrency and atomic owner admission require owner-side evidence.

Keep protocol bookkeeping and polling loops out of the model prompt. The
adapter quotes no message body into the start marker. Original content remains
in the scoped mailbox. Whether a host preserves human instructions through
compaction requires a separate controlled experiment.
