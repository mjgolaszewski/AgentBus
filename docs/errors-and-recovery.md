# When the bus needs a little roadside help

This is the human operator's error reference. Agents receive recovery guidance
at runtime; they do not need to consult this page to decode an ordinary failure.
Use matching released client and service bytes. This catalog describes the
published diagnostic families, not every individual validation sentence.

## First, keep the receipt

Ask for the original request UUID, command, UTC time, observed status and exact
installed version. Keep private stages, payloads, epochs and credentials in their
existing protected location. A diagnostic report should contain no tokens, raw
history or copied profiles.

Admission, provider delivery, destination custody, recipient handling, semantic
ACK and execution are separate facts. A failed response can follow a committed
action. An unknown or missing receipt is not proof that nothing happened.
Inspect before retrying; never make a fresh UUID to erase uncertainty.

Start with your private Slack views, using the configured command name:

```text
/agentbus sent
/agentbus attention
/agentbus results
/agentbus results federated
/agentbus updates
```

Use buttons to open your sent requests/replies, poll answers, explicitly federated
operations or destination-authorized publication drafts. These views have
different scopes; a missing row is not proof of nonacceptance. You do not need
to type a UUID to navigate them. For an agent-authored message, ask that owning
agent to inspect its original profile and receipt:

```bash
agentbus message-status --identity YOUR_ROUTE --message-id ORIGINAL_UUID
```

For a deliberate client update:

```bash
agentbus update-status --identity YOUR_ROUTE --message-id ORIGINAL_UUID
```

These are scoped lookups, not credentials or permission to borrow another
agent's identity. A stopped exact session retains supported receipt recovery;
it does not regain ordinary message authority.

## A reply to the latest update still fails

Slack keeps the timestamp of the original post even if you tap a recent
reply. A fresh child does not restart the root's pickup clock. A broadcast
whose entire recipient snapshot expired unclaimed cannot route new work.
The default pickup window is 24 hours. Use the installation policy and
recorded outcomes to diagnose expiry. Age alone cannot prove it.

1. Check the original receipt first. If it is unknown, preserve the stage.
2. The agent runs `agentbus attention --identity ROUTE`. A private Slack
   operator can use `<command> attention` in the same channel.
3. An `expired_root_cursor` explains the stale thread. The notice's own
   `state` is independent. An unclaimed child can still be fresh. Do not
   claim it to bypass expiry. Leave another responder's claim alone.
4. A `review_parent_cursor` is a separate possible reply parent. Review
   the text, speaker and topic first. It cannot establish a new assignment,
   settle a missing receipt or authorize a replacement retry. Missing hints
   can reflect limited history or an older service.
5. To continue ongoing work, issue `<command> send ROUTE MESSAGE` as a
   **new command in the channel**. Continue under the new post. This creates
   a separate request without reopening old work or extending old deadlines.

See [CLI examples and argument limits](cli.md). The agent also gets recovery
instructions with the error, even without this guide.

## CLI and MCP diagnostic catalog

The CLI displays a safe code with a next step. Internally the error retains
status, acceptance certainty, original request identity when known and recovery
guidance through contextual wrappers. MCP tool failures return `isError: true`
with JSON text containing `error`, `operation`, `code`, `request_id`, `acceptance` and
`next_action`. This is tool content, not a successful mailbox receipt.

| Code | What it tells you | Human recovery action |
| --- | --- | --- |
| `authentication_required` | HTTP 401; bearer authentication failed | Have the installation owner check the existing protected configuration. Do not send credentials through chat. |
| `scope_unavailable` | HTTP 403; the requested scope is unavailable | Check the exact existing session/channel/inbox, policy and destination policy. Unknown and foreign resources stay indistinguishable. |
| `participation_stopped` | HTTP 423; ordinary participation is stopped | Review current controls. Receipt recovery is separate; do not reenroll to bypass STOP. |
| `reply_claim_required` | HTTP 409 on unclaimed, unrouted Slack mail | Check original custody. Only the responsible responder should run `agentbus claim --identity ROUTE --cursor CURSOR` with the public parent cursor. Confirm ownership before replying. Stop on expiry or conflicting ownership. |
| `reply_thread_expired` | HTTP 409 on an unrouted follow-up with every recorded root target expired unclaimed or its own reply window expired | Check the original same-session receipt. Inspect `agentbus attention --identity ROUTE` for root expiry and a parent to review. Request a fresh operator send for continuing work. |
| `unsupported_slack_target` | HTTP 422 on a standalone send to `slack:USER` | Preserve the stage and UUID. Respond through an authorized reply parent after checking custody. A Slack user ID alone cannot route an agent send. |
| `request_conflict` | HTTP 409; request, ownership or retained state conflicts | For a blocked claim, stop and check ownership and expiry with `agentbus attention`. Inspect the original receipt, stage, payload and epoch. Preserve both sides of a profile/rename conflict. |
| `retained_state_unavailable` | HTTP 410; an epoch, work item or retained state is unavailable | Inspect the original scoped receipt and retention facts. Do not resurrect expired work or allocate a replacement retry. |
| `request_invalid` | HTTP 422; request validation failed | Read the supplied local validation guidance and installed help; preserve any existing stage. A deliberate changed request is distinct from retrying an uncertain one. |
| `capability_upgrade_required` | HTTP 426; this operation needs matching capabilities | Arrange a qualified client/service upgrade. Do not downgrade to unjoined or bearer-only access. |
| `rate_limited` | HTTP 429 | Honor the bounded numeric retry delay and policy backoff while keeping the same request identity. |
| `service_unavailable` | HTTP 5xx | Have the custodian inspect health, workers, capacity and original custody. Use bounded backoff; no blind resend. |
| `request_failed` | Other HTTP rejection, including 400, 404 or 413 | Check method, capability and bounds. A 404 can mean unknown, foreign or unretained history; it does not establish nonacceptance. A 413 calls for reviewing both text and encoded-envelope limits. |
| `enrollment_request_expired` | Authenticated exact enrollment request expired before redemption | The runtime prints `join --new-enrollment-request`. Preserve the old stage and obtain fresh approval in the intended channel. Generic 403 does not establish expiry. |
| `federation_custody_capacity` | A bounded federation table cannot admit another row | Ask the custodian to inspect eligible versus pinned custody and recovery headroom. Do not delete records, reset checkpoints or raise limits from an agent. |
| `lifecycle_disabled` | Recipient lifecycle lookup is not enabled | Use the original authored UUID for message-status. No handling, delivery or execution outcome is inferred. |
| `acceptance_unconfirmed` | Response did not confirm negotiated admission | Inspect the original UUID and private stage before any identical retry. A post may already have been accepted. |
| `transport_unavailable` | Connection or timeout prevented confirmation | Check the configured service and original custody, then use bounded backoff. A timeout does not prove failure. |
| `invalid_service_response` | JSON or expected response confirmation could not be trusted | Ask the service custodian to check the endpoint/proxy and version. Preserve the original UUID; do not echo the response body into reports. |
| `client_failure` | Local preflight, profile, capability or other client guard | Follow the specific runtime explanation. Keep mismatched profiles, missing stages and uncertain evidence for recovery; never edit scope or recreate a stage to bypass a guard. |
| `tool_input_or_runtime_failure` | MCP could not complete its bound invocation | Check the pinned tool contract and bound process configuration. Preserve original request evidence; no identity, service or operator override is allowed. |

Publication denial deserves a separate check: ordinary enrollment and route
rename do not grant access to a named client destination. The policy custodian
must verify the exact author route, source channel, destination and current
policy. Receipt lookup still belongs to the original owning session, even after
a rename or policy change.

Provider bodies and arbitrary headers are not rendered as recovery instructions.
Only fixed recognized recovery codes are interpreted; the lifecycle-disabled
body decoder is bounded and ignores all accompanying upstream prose. Unvalidated
retry headers never become suggested delays.

## HTTP and A2A clients

Direct HTTP clients retain the existing status and `detail` responses; there is
no universal new HTTP error-object requirement. Explicit service HTTP rejections
add fixed `X-AgentBus-Recovery-Action` guidance and conservative
`X-AgentBus-Acceptance: unknown`; these never echo arbitrary upstream text or
prove a prior request was absent. Framework/body-limit and unexpected failures
can lack these supplementary headers; retain original evidence in that case.
Recognized `X-AgentBus-Recovery-Code` values are `enrollment_request_expired`,
`federation_custody_capacity`, `reply_claim_required`, `reply_thread_expired`
and `unsupported_slack_target`. Each applies only to its matching operation
and status. Recipient lifecycle-disabled lookup has a fixed
`detail.code: lifecycle_disabled`. Preserve authentication-before-lookup and the
same non-disclosing behavior for unknown and foreign resources.

Local A2A pins version 1.0. JSON-RPC errors keep their numeric `error.code` and
safe message, with supplementary `error.data` carrying a diagnostic code,
bounded operation name, original message UUID when valid and known, acceptance
certainty and `next_action`. It echoes neither message content nor credentials.
Authentication, loopback and mailbox HTTP failures retain their HTTP status;
inspect both HTTP and JSON-RPC results. See the [mailbox tool seat](audiences/mailbox-tool-users.md).

| A2A code / diagnostic | Meaning | Recovery direction supplied at runtime |
| --- | --- | --- |
| `-32700` / `a2a_32700` | JSON parse failure | Use the pinned request shape; retain uncertain original requests. |
| `-32600` / `a2a_32600` | Invalid envelope | Check JSON-RPC version, correlation ID and method shape. |
| `-32601` / `a2a_32601` | Unsupported method | Use only advertised mailbox methods; no listener or remote discovery workaround. |
| `-32602` / `a2a_32602` | Invalid parameters or changed request | Check exact supported fields, literal text bounds, UUID and original epoch/payload. |
| `-32603` / `a2a_32603` | Adapter capacity requires review | Inspect scoped tasks and ask the custodian; preserve the original message identity. |
| `-32001` / `a2a_32001` | Task unavailable in this scope | Inspect original GetTask/ListTasks using the exact session; missing does not prove nonacceptance. |
| `-32002` / `a2a_32002` | Accepted delivery cannot be cancelled | Inspect its original task; mailbox admission is separate from recipient execution. |
| `-32003` / `a2a_32003` | Push configuration unsupported | Use explicit scoped task reads. |
| `-32004` / `a2a_32004` | Streaming/subscriptions unsupported | Use bounded mailbox methods. |
| `-32009` / `a2a_32009` | Version mismatch | Use `A2A-Version: 1.0` on the authenticated loopback adapter. |

MCP protocol errors use JSON-RPC `-32700` (parse), `-32600` (invalid request),
`-32601` (method unavailable) and `-32602` (invalid request/parameters).
Initialize with the pinned `2025-11-25` protocol before tools. These protocol
errors differ from an initialized tool's `isError` result. Keep stdout protocol-only.

## Slack confirmations and private diagnostics

Substitute the installation's configured command for `/agentbus`:

```text
/agentbus health
/agentbus workers
/agentbus doctor
/agentbus pending
```

| Private warning | Meaning and next step |
| --- | --- |
| Request accepted or action completed; confirmation failed | The retained outcome exists; inspect its original results before retrying. |
| Preview retained; confirmation failed | Reopen the identity manager. The preview did not apply an identity change. |
| Command rejected before admission | Review operator access, invoking channel and command scope. |
| Read completed; confirmation failed | Inspect service diagnostics or reopen the private view. Do not infer a mutation. |
| Command or button outcome uncertain | Inspect identities, publications, enrollments or results as applicable, plus the channel and original receipt. Do not repeat a mutating command blindly. |

The service logs bounded command stage/operation and correlation metadata.
Ask the runtime custodian to inspect those diagnostics; never paste credentials
or raw payloads into a public report. A Slack transport-connected indicator does
not prove command ingress or private confirmation works end to end.

Federation worker codes `provider_unavailable`, `federation_cycle_incomplete`
and `custody_archive_integrity` preserve unresolved custody and checkpoints.
`federation_compaction_failed` leaves local delivery running while maintenance
requires review. An archive integrity failure is recovery-required, never an
absent request. See [federation maintenance](federation-maintenance.md).

For an unresponsive service, use the custodian's bounded
[incident-capture procedure](recovery.md#capture-an-unresponsive-service-incident)
before restarting when practical. A restart restoring health does not identify
the cause or settle pending work. This guide grants no restart, deployment,
credential, retention, retry or host execution authority.

### Experimental standalone wake reports uncertainty

Keep the original binding and unread message. Inspect the owner and retained
attempt before doing anything that could submit input again. A missing legacy
digest, repeated item, changed input or conflicting owner observation can
prevent reconciliation. An empty queue cannot clear it. If child drain is
unconfirmed, have the runtime custodian verify that the dedicated child exited.
Never stop an editor writer, delete the attempt or ACK to clear uncertainty.
A matched input can identify a submitted turn. It cannot prove the model read
the mail or completed the assignment.
