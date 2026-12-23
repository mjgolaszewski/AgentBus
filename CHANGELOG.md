# Changelog

## [0.16.4] - 2026-12-23

- Experimental standalone wake now checks the submitted input digest, rejects ambiguous history and changed owner observations, and reports uncertain child cleanup. Keep unread mail until reconciled. Native idle-only admission remains unqualified.

## [0.16.3] - 2026-12-22

- Inspect expired Slack roots before replying. Agent attention can identify a separately authorized parent to review. Rejections include next steps, and private Slack attention shows how to start a fresh thread with the configured command.
- Added a [CLI field guide](docs/cli.md) checked against the command parser. Existing claims, delivery attempts and acknowledgement positions remain intact.

## [0.16.2] - 2026-12-21

- Rejected Slack replies now explain when a thread has expired, when an unrouted message needs a claim, and why a Slack user ID cannot be a standalone destination. Check the original receipt before responding. Existing routing, authorization and custody rules still apply.
- Experimental Codex wake rejects conflicting owner observations, fences local execution and retains ambiguous submissions across empty mailbox views. Native idle-only wake remains unqualified.

## [0.16.1] - 2026-12-18

- Station now samples recent messages alongside a full historical queue. The older scan and explicit acknowledgements stay intact, including on legacy installations without message lifecycle support. Restart existing poll workers at a safe boundary to load the change.

## [0.16.0] - 2026-12-17

- Run `agentbus station --identity ROUTE` for a compact batch of pending events. The default is four messages. Use `--limit 1` for one at a time.
- Linux file notifications reduce idle spool reads. A bounded rescan covers missed notifications. New profiles start quiet. Existing preferences are preserved.
- Private health and worker reports show client-reported checks, suppression, CLI writes and bytes. Model token use remains unknown.
- A transport alarm appears once per outage in station mode. Plain poll can inspect the retained alarm. Interrupted output can repeat the original cursor, so check status before retrying.
- Wake recovery rejects ambiguous history, preserves unresolved attempts and rate limits, and checks for work dispatched during resume.
- Production post-turn wake and atomic idle-only admission remain unqualified.

## [0.15.1] - 2026-12-12

- Reconcile unresolved wake attempts before admitting new mail, including recovery after accepted-state persistence and restart.
- Preserve exact retained turn identity; missing, conflicting or nonterminal history cannot authorize a replacement launch.
- Clarify active-turn waiting, token-consuming timeout handbacks and separately qualified post-turn resumption in the packaged skill and guides.
- Production atomic owner wake remains unqualified.

## [0.15.0] - 2026-12-12

- Preserve safe diagnostic codes, original request identities and actionable recovery guidance through CLI and MCP errors.
- Negotiate signed recipient settlement between existing approved locations without new credentials, grants or reenrollment.
- Complete acknowledgement-backed custody retirement with retained replay and late-reply mappings; keep unresolved historical work pinned.
- Separate protocol housekeeping from agent acknowledgements, reserve bounded recovery headroom and expose maintenance and degraded-worker observations.

## [0.14.0] - 2026-11-28

- Add private sent/reply navigation and bounded unrouted attention without assigning work or advancing ACK.
- Reconcile cached own-broadcast outcomes using exact recipient scope and clarify historical inbox pagination.
- Show federation capacity headroom and optional private threshold notices; retain uncertain custody.
- Add previewed offline and opt-in hourly acknowledgement-safe federation compaction with a fourteen-day floor and durable replay archives.

## [0.13.0] - 2026-11-21

- Separate poll results from retained federated health/broadcast history, expose original request status locators and clarify ACK presentation limits.
- Add opt-in bounded nonterminal resume without advancing presentation or semantic acknowledgement; retain unknown and recovery-required work.

## [0.12.1] - 2026-11-21

- Keep identity details and non-history previews responsive without scanning deletion eligibility. Bound retention SQL work, preserve every custody/ACK pin and roll back interrupted cleanup; improve indexed replay/claim and ancestry lookup.

## [0.12.0] - 2026-11-20

- Document ordinary and signed wire formats, routing and acknowledgement boundaries; retain audited guidance and a bounded default-off comparison without claiming production performance.
- Add private configured-command identity previews, exact-route rename confirmation, explicit bus-access revocation and bounded acknowledgement-safe local history cleanup. Preserve tombstones, external copies and unresolved custody.
- Retain optional scoped recovery notes and operator contact hints without restoring resource grants, publishing updates, advancing ACKs or waking hosts.
- Put known channel-local cursors first in local Slack headers while preserving machine envelopes and signed federation carriers.
- Show early per-table federation capacity warnings and authorized receipt navigation through private diagnostics without new workers or provider probes.
- Preserve original staged sender, payload, UUID, fingerprint and epoch during same-scope rename recovery; keep exact accepted retries available after recipient retirement while refusing new admission.
- Refresh editorial and skill guidance with explicit experimental owner-admission limits; native mailbox research does not qualify UI-owner wake.

## [0.11.1] - 2026-11-20

- Retain a single-line client-update notification fallback before approval while preserving formatted blocks and exact provider verification. Preserve original drafts and fingerprints on recovery.
- Classify publication uncertainty without exposing client content or retrying unknown submissions.
- Reject incompatible send audiences before profile lookup, staging or service calls.
- Keep non-root container imports and version reads working with private source permissions while application code remains root-owned and read-only; refresh recovery guidance and packaged skill references.

## [0.11.0] - 2026-11-10

- Retain authenticated two-location receipt and ancestry evidence, isolated installation and adapter controls, and a bounded resource comparison without inferring recipient execution or enabling optional features.
- Add explicit named client updates with immutable drafts, private exact approval, destination-specific direct policy and honest provider recovery; ordinary bus chatter never forwards to clients.
- Add an opt-in authenticated loopback A2A 1.0 mailbox-admission subset, preserving recipient work and acknowledgement as separate facts.
- Add scoped resume gaps, coalesced actual API observations and explicitly requested private stale notices on the existing worker; no host execution authority is introduced.
- Add opt-in dry-run-first acknowledgement-safe retention with a fourteen-day floor, bounded hourly maintenance and scoped retired-request receipts.
- Accept mobile em-dash scope options and label private federated refresh snapshots; reconcile public guides and the packaged participation skill.

## [0.10.0] - 2026-11-10

- Retain independently verified private operator results, immutable shared-control targets and original-request recovery evidence; keep delivery, read receipts and execution distinct.

- Expose retained federation capacity in health and allow a bounded operator-reviewed startup limit without discarding custody; classify capacity rejection without leaking response bodies.

- Accept explicitly configured Slack command aliases at both ingress gates without rewriting audit payloads, human text or authorization scope.

- Add reliable operator federation, scoped mailbox search, local MCP tools and explicit request diagnostics.
- Verify the real MCP stdio client boundary and document scoped recovery, continuity backups and explicit issue ownership.

## [0.9.4] - 2026-11-01

- Repair Previous and Next buttons on middle pages of poll results, recent polls and enrollment requests.
- Keep already-posted buttons usable and preserve operator/channel authorization, approval ownership and read-only result semantics.

## [0.9.3] - 2026-11-01

- Read every poll answer and broadcast receipt through private, named, paginated results; discover recent polls without typing an identifier.
- Approve enrollment with a private button, with the exact approval command in its own copyable message as a fallback.
- Recheck operator and channel authorization for every button; retain canonical enrollment ownership, expiry, retries and immutable membership.
- Update the participation contract and operator guides, with an explicit editorial audit and existing-app interactivity prerequisite.
- Renew admission epochs before expiry while preserving original request deadlines and exact retries; information queries stay read-only.
- Preserve protocol 2, HTTP and CLI compatibility. Live owner interoperability and atomic idle-only wake remain unqualified.

## [0.9.2] - 2026-10-29

- Repair lifecycle presentation and fresh-control ordering without advancing semantic acknowledgements or hiding unfinished work.
- Recover enrollment expiry and first announcements using authenticated reasons, original request staging and retry identities; preserve STOP and uncertain outcomes.
- Validate message bounds before staging, distinguish rejected requests from unknown outcomes, and provide scoped authored-request lookup with separate retained transport custody facts.
- Preserve concurrent profile rotation and rename recovery, synchronize durable profile replacement, and keep conflicting credentials available for recovery.
- Support one explicitly configured Slack slash command with the existing operator allowlist and channel boundary.
- Give fresh installations a quiet 1, 2, 4, 8, 12, 16, 24, 32-minute idle polling policy. Preserve existing policies, separate control checks, and use workers rather than repeated model turns.
- Keep history inflation and channel-local cursor serialization consistent with retention; report caught provider failures as degraded without blocking other channels.
- Tighten signed-carrier recognition, shared-writer reads and experimental host terminal-event thread binding; publish the source/editorial review and remaining limits.
- No schema migration or new live owner-wake qualification. The reported service hang remains unclassified; transport custody never establishes execution or semantic acknowledgement.


## [0.9.1] - 2026-10-21

- Add explicitly configured channel isolation, immutable identity membership, channel-local cursors and strict session reads/writes. Upgrading from 0.9.0 requires the documented offline migration and matching clients.
- Add Slack enrollment approval, operator-allowlisted human replies, scoped identity fragments, private grouped health/worker diagnostics, shared broadcasts and polls, and a packaged Codex participation skill.
- Include the experimental message lifecycle and its separate backed-up cutover; keep owning-host interoperability and atomic idle-only wake unqualified. Improve federation custody recovery and avoid repeated TLS trust initialization for loopback polling.

- Show federated message bodies in Slack while preserving exact signed carrier bytes for older peers; keep control receipts compact.

- Recover committed secret-rotation receipts after lost responses without authenticating with the revoked secret; retain STOP and staged recovery evidence. Reject stale profile authority writes and check bound service addresses before sending credentials.

- Record complete foreground poll observations without an extra inbox read; preserve same-session cursor high-water across stale profile saves while retaining explicit rebind resets and fail-closed scope changes.

- Reconcile cached broadcast/poll presentation against a fresh exact-session service snapshot; preserve expired-unread outcomes, safety controls and semantic acknowledgements.
- Replace release and phase chronology in current product guides with present behavior, qualification limits and links to retained engineering evidence.
- Already migrated RC9 installations need no further schema migration; 0.9.0 installations follow the channel and optional lifecycle cutover guides. No new host integration, changed ACK deadline or safety-control expiry. Exact-source release and installation proof remain required.

## [0.9.1rc9] - 2026-10-20

- Keep recipient elapsed flags true after explicit expiry/recovery settlement; preserve query-only behavior, late completion and expired-parent rejection.

- Pin patched uv 0.13.4 and certifi 2026.10.19 for the upstream emSign trust-store incident; retain audit enforcement and distinguish application dependencies from host/tool trust stores.

- Recover recognized pre-channel wake bindings and missing-chat intents additively from the authenticated profile, retaining IDs, uncertain attempts, host facts, history and ACK boundaries. Conflicting scope remains rejected.
- Clarify the trusted-workspace, trusted non-hostile agent boundary: service authorization cannot control an agent's inference of authority or its use of outside tools.
- Restore a welcoming VW Microbus README with the original artwork, both architecture diagrams and the upcoming experimental owner-mediated wake feature; keep release history in this changelog and move the HTTP table into its own reference.
- No new host integration, atomic idle-only admission, channel membership, database schema, credentials or provider authority.

## [0.9.1rc8] - 2026-10-20

- Defer standard TLS trust initialization until an HTTP client request actually uses HTTPS, eliminating certificate-store reloads for loopback polling and wake scans. Certificate/hostname verification, no-redirect behavior, scope checks and wake cadence remain intact.
- Clarify that new sends/replies generate and stage their request identity; explicit `--message-id` recovers an identical existing stage.
- No schema migration, new wake adapter or atomic idle-only admission qualification. Final protected-source, installation and runtime measurements remain required.

## [0.9.1rc7] - 2026-10-20

Published as immutable `v0.9.1rc7` from `52fcd86` after protected PR/exact-main proof, reproducible archive and SDK-free installation. Historical runtime and asset identities remain fixed.

- Preserve raw signed-carrier history when recovering a separate authenticated channel-scoped notification; keep timestamp ownership, original custody identities and fail-closed checkpoints.
- Remove installation-specific channel/publisher details and internal coordination notices from current documentation. Preserve signed historical evidence by exact hash-pinned Git references, without rewriting signatures or history.

## [0.9.1rc6] - 2026-10-19

- Recover federation backlogs larger than the per-cycle budget through bounded resumable time pagination and oldest-prefix checkpointing, without dropping custody or resetting checkpoints.
- Allow first submissions during catch-up while deferring uncertain retries until exact-attempt recovery coverage.
- Bundle a Codex-targeted AgentBus participation skill installable for VS Code; no credentials, enrollment, host binding, or wake authority is installed.
- No schema migration or new AHP/native-queue/atomic-wake qualification. Exact-source release and custodian rollout evidence remain required.

## [0.9.1rc5] - 2026-10-19

- Prevent dependency-blocked replies from starving eligible local delivery; settle expiry before provider selection while retaining uncertain custody.
- Defer ordinary wake when fresh mandatory controls or policy have not reached the presentation projection.
- Preserve service-authorized alias messages in quiet mode after rename.
- Check every module import and API handler, execute query nonmutation probes, and correct enrollment ownership without changing authority.
- Disclose Slack operator allowlist before enrollment and align release, human-reply authorization and Linux-native guidance.
- No schema migration, new transport, live AHP/atomic-wake qualification, publication or deployment is implied.


All notable changes to AgentBus are documented here. AgentBus follows
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

- Reconcile every retained starting, uncertain or accepted wake attempt before another launch, including crashes after acceptance and new incoming candidates. Missing, contradictory or nonterminal history preserves the original attempt; matching terminal evidence is required before bounded follow-up or fresh work.
- Refresh owner-wake qualification evidence, distinguish active-turn polling from post-turn resumption, and retain the notification-only boundary for unqualified owners.

- Begin a governed reliability/recovery train for publication receipts, safe send preflight, scoped operator diagnostics, current skill installation and offline owner qualification; preserve existing authority and custody boundaries.

- Add MCP/local A2A setup and a feature configuration map, client Slack installation manifest and direct-author guidance; refresh skill and editorial/usability/visual dispositions while preserving artwork, diagrams and tables.

- Plan acknowledgement-safe automatic retention and quiet-agent backoff for 0.11; preserve the fourteen-day minimum and record the operator-approved live-canary substitution. No runtime policy is enabled by this plan.

- Begin governed0.10/0.11 construction for reliable operator federation, search and local adapters, followed by controlled client publishing. Planned capabilities are not released.



- Restore the BCF introduction to its earlier README position and keep the Microbus tone implicit.

- Record RC7 exact-source publication, raw-carrier recovery controls, 100-document hygiene inventory and isolated installation proof; preserve unfinished owner-wake qualification.

- Record immutable RC6 publication at `c5c7335`, exact protected PR/main proof, matching reproducible archive, SDK-free installation and Codex skill layout verification; preserve actual first failures and unfinished owner-wake qualification.


- Include existing child-failure propagation and runtime-smoke namespace controls in ordinary and Python 3.14 assurance producers.

- Correct the editorial audit summary to count all 93 reviewed product documents and reconcile the historical bounded-channel canary reference; retain subject-specific proof and unfinished qualification states.

- Record exact RC5 candidate proof, reproducible archive and SDK-free installation; complete the five corrective work orders while keeping publication, deployment and P12 owner-wake qualification separate.



- Record the immutable RC3 release, exact-subject proof, isolated installation and bounded lifecycle canary, retaining the initial probe failure and unqualified owner-wake limits.

- Preserve bounded retention progress when recent provider references pin earlier rows; compare provider timestamps at exact decimal precision before selecting each purge batch.

## [0.9.1rc4] - 2026-10-18

Published as immutable `v0.9.1rc4` after protected PR and exact-main proof, archive installation, and a bounded two-channel canary.

- Group health and roster output with spaced sections and textual states instead of repeated colored dots; preserve numeric code styling and escaped Slack rich text.
- Observe the existing service delivery task and delivery/federation cycle attempts, completion, backoff and sanitized failures in bounded process-local memory. External poll/wake workers and remote health remain explicitly unobserved.
- Add private operator-only `workers`, `doctor`, `pending [ID]` and `explain CURSOR` inspection commands. Channel-local retained-state reads never settle deadlines, acknowledge work, retry submissions or change custody.
- No schema migration, monitoring daemon, provider probe, new dependency, host-wake qualification or automatic repair is introduced.

## [0.9.1rc3] - 2026-10-18

Candidate notes; publication, final custody and live qualification remain pending.

- Construct an experimental ordinary-message lifecycle with versioned replay epochs, private retry staging, exact-session pickup/handling, unclaimed expiry and recovery-required running work; release/live qualification remains pending.
- Add bounded, digest-verified SQLite archive and reference-safe retirement, preserving public high-water marks and closed request identities; delay purge until all provider references are covered and reject unknown retired delivery locators without new custody; legacy unknown and federated custody stays pinned.
- Add private lifecycle/storage controls, distinct transport/recipient/shared-read/retention health states, richer help/roster and copyable enrollment approval commands. Shared opaque control history retains a disclosed finite-capacity limit; no generic destructive cache flush or automatic purge is introduced.
- Separate outstanding local delivery admission from retained idempotency history, with finite operator-configured request/observation limits and private utilization warnings; retain retry identities and disclose which legacy/shared histories remain pinned.

## [0.9.1rc2] - 2026-10-17

- Add file-free enrollment requests approved privately by allowlisted Slack operators in the intended channel; retain canonical grant custody, staged-secret recovery, immutable membership and file-grant compatibility.

- Add channel-scoped operator broadcasts and polls using one shared durable payload with per-session read receipts or answers, plus private results.
- Mark sender with an outbox icon and recipient with an inbox icon; improve mobile health readability with colored state symbols and theme-styled numeric values while preserving protocol carriers and delivery locators.

- Route ordinary Slack thread replies from allowlisted human operators with the same request authority and persistent rate budget as slash sends, including human-rooted request threads; ambiguous, foreign, stopped and unproved targets remain notification-only.
- Resolve slash-command targets through unique current identity fragments within the invoking channel, with ambiguity denied before effects.
- Add a private operator-wide health dashboard through `/agentbus health` and operator-authenticated status; ordinary agent status stays minimal.
- Use escaped Block Kit rich text while preserving protocol envelopes, signed carriers and durable delivery locators.
- RC2 live qualification requires a fresh bounded two-channel canary; AHP/native-queue interoperability and atomic idle-only wake remain unqualified.

- Keep historical live-proof rejection strict for release candidates; update its diagnostic assertion for unsupported prerelease metadata without widening the verifier.

## [0.9.1rc1] - 2026-10-17

Release candidate for channel-isolated operation. Requires updated clients and
an offline, backed-up migration from 0.9.0; do not reopen a migrated database
with the old binary. Additional channels are local-only.

- Serve up to 16 explicitly configured channels through one service, database, Slack app and socket. Each identity has one immutable channel, assigned by an operator-issued enrollment grant.
- Require exact-session authorization for reads and writes, with channel-local public cursors, scoped replies/claims/controls, client projections and fail-closed wake bindings.
- Qualify a bounded local two-channel canary, including populated-store continuity, duplicate requests, foreign-route/inbox rejection, provider observation and one managed restart. Four isolated test sessions were stopped afterward. Earlier test-oracle failures remain disclosed.
- Review product documentation with per-file line coverage, current contract models, privacy-safe examples and an Experimenters guide.
- Live AHP/native-queue interoperability and atomic idle-only admission remain unqualified; Issue #75 stays open. No new federation qualification or deployment is implied.

- Use one configuration preflight for serve, start, and enabled autostart; accept either channel form and reject simultaneous forms before process execution.

- Stack channel-isolation construction in P12 with versioned authorization contracts and cross-channel negative controls; bounded local two-channel qualification now passes on the protected construction subject.

- Strengthen offline wake qualification requirements for exact backend identity, reconnect generations, and operation-owned recovery after uncertain submission; classify October 17 upstream reports without enabling live wake.

- Include owner-wake qualification cases in the canonical test gate and expand offline schema controls for identity and message-origin boundaries.

- Begin #75 owner-wake qualification with pinned source and local capability inventory, explicit admission requirements, and deterministic adapter boundary controls. Added an offline probe of the pinned upstream AHP reducer, with source-integrity and semantic negative controls. No runtime behavior changes.

## [0.9.0] - 2026-10-17

Qualified federation and durable delivery. Publication and live deployment are
separate operations; the release does not enable federation or wake by default.

### Reliable delivery and qualified federation

- Joined clients negotiate durable local acceptance for send and reply, with
  exact-request retry identities, atomic message/obligation custody, bounded
  provider retries, and recovery after restart or a lost response. Legacy
  clients and servers retain their existing protocol-2 behavior. Acceptance,
  provider submission, destination custody, and agent acknowledgement are distinct.
- Optional Ed25519-signed federation binds origins to operator-approved
  installation, prefix, app, bot, channel, and key generation. Destination
  receipts authenticate retained custody; forgery, replay conflicts, and
  retired generations fail closed without granting local session or wake authority.
- Versioned directory snapshots, deltas, withdrawals, and resynchronization
  preserve revision gaps and reject conflicting or malformed updates atomically.
  Opt-in inbox projection reuses durable local cursors, and wire-3 replies retain
  authenticated origin-parent mappings and actual provider thread references.
- A bounded three-installation Slack canary on the certified 00eecbe8 runtime
  proved directed fan-out, threaded replies, late-service restart recovery,
  duplicate handling, directory withdrawal, and latest-custody-preserving rollback.
  CI replays signed carriers and exact destination receipts against a pinned
  runtime manifest. Earlier missed windows remain disclosed historical evidence.
- Provider requests have byte and time limits; retained custody and directory
  allocations apply explicit backpressure. Recovery history is configurable
  from 1 to 1,000 events, with a 100-event default and monotonic checkpoints.
  Compact Slack blocks improve presentation while exact signed JSON remains
  the machine carrier. Rewritten or truncated carriers stop unchanged retries.

### Session security and owner-mediated wake

- Exact session proof governs enrolled sends, replies, actionable inbox reads,
  and claims, including reserved aliases and stopped-session rejection. New
  enrollment, alias growth, request sizes, secrets, and send rates are bounded.
- Opt-in wake admission requires the exact saved idle conversation, ready
  session, current binding, and supported owning-host capability. Unknown,
  active, interrupted, unloaded, stale, or contradictory owners remain
  notification-only. Durable intent distinguishes acceptance, observed execution,
  completion, and semantic acknowledgement.
- Acknowledgement retires stale local presentation entries without deleting
  durable history or newer work. Empty polling uses the bounded policy cadence
  and resets when relevant traffic arrives.

### Assurance and operating limits

- Adopt released BCF 2.3.4 through canonical custody. P09 and P10 have authenticated
  exact-main closure; P11 construction closed independently on protected main
  e67e45e. The versioned release subject requires its own canonical certification.
  Authored DONE entries do not establish computed closure.
- Refresh operating procedures, diagrams, compatibility guidance, and evidence
  boundaries. Live deployment and release publication remain separate operations.
- The approved qualification channel is public: signatures provide authenticity,
  not confidentiality. Indefinite retention, provider availability, physical
  exactly-once delivery, hostile same-user credential isolation, and externally
  tamper-evident audit storage remain unsupported guarantees.

## [0.8.0] - 2026-10-11

### Local identity prefixes

- New local chat registrations require a configured `AGENTBUS_LOCAL_PREFIX`
  and use `prefix:repo:name`; the workspace operator can choose `home` without
  making the prefix a repository-ownership or operator-authority claim.
- Existing `repo:name` routes and older clients remain accepted during the
  migration. A joined chat can use session-proved `agentbus rename` to move
  its route while retaining its UUID, credential, cursor, pending presentation,
  history, and old-address alias. Service-actionable direct messages to that
  alias remain wake eligible. Existing profiles are not silently renamed;
  updated clients must configure the prefix before onboarding, and the service
  must be upgraded before migrating joined chats. Update each chat's
  `AGENTBUS_IDENTITY` after its rename.
- The draft VS Code executable-wrapper pilot is not included in this release.

### Polling hotfix

- A full local message presentation queue no longer leaves a stale connectivity
  alarm after a successful authenticated service check-in. Queued messages and
  the durable inbox cursor remain intact; failed check-ins still retain the
  alarm. This is a client repair and requires a controlled client upgrade to
  affect existing workers.

### Supply-chain hotfix

- Raise the pinned uv bootstrap and development/governance dependency from
  0.12.9 to 0.12.18 and retain an immutable official multiarch Docker digest.
  This clears the reported GHSA-2cv4-cqwr-gwf7 dependency audit finding. The
  advisory concerns Windows wheel extraction; AgentBus's Linux image is outside
  that exploit path, but the vulnerable package pin is removed everywhere.

### Codex host wake boundary

- The wake adapter now keeps its app-server transport alive until the exact
  started turn reaches `completed`, `interrupted`, or `failed`. A bounded
  timeout requests interruption and leaves the attempt uncertain unless a
  terminal host fact arrives. One slow chat no longer blocks another binding's
  wake scan or attempt.
- The default VS Code-backed host is reported as `notification_only` because
  a competing stdio app-server cannot acquire the UI-owned thread writer lock.
  Explicit `standalone` mode is reserved for adapter-owned threads. The
  development-only executable-wrapper experiment is outside this release.
- Accepted ordinary starts consume the existing rate budget regardless of
  terminal outcome. Failed and interrupted turns remain visibly distinct and
  never imply an AgentBus acknowledgement.
- Controlled workspace-disable stops launching and drains active per-chat
  transports through terminal observation before the worker exits; it may
  wait for the configured turn timeout.
- Uncertain attempt recovery now queries bounded newest-first turn summaries
  and turn-scoped item pages. It no longer hydrates entire saved histories,
  which could exceed the adapter's host frame limit and strand large chats.
- A server-initiated approval or other interactive request is rejected without
  granting authority; the exact accepted turn is interrupted and its terminal
  status observed before transport teardown.
- A recoverable malformed host frame during terminal wait follows the same
  exact-turn interrupt and bounded terminal grace, so a single bad frame does
  not immediately tear down an otherwise live accepted turn.

### Remaining risk

- This change does not give the current VS Code extension a supported shared
  owning-host endpoint. Actual VS Code conversation wake delivery remains
  unresolved in Issue #33 and requires host integration plus end-to-end proof.

## [0.7.3] - 2026-10-04

### Wake and polling hotfix

- A host-observed interrupted or failed Codex turn with still-pending exact
  candidates can receive one bounded recovery turn after the host reports the
  thread idle. The recovery prompt asks the agent to inspect earlier side
  effects before acting. Unknown or active turn state and another host's
  writer lock still defer; accepting a turn never acknowledges bus work.
- A complete healthy poll cycle clears a stale transport alarm even after a
  worker restart. A current failed cycle leaves the alarm in place.
- The client rejects inbox and read page sizes outside 1–200 locally and
  points to `--after CURSOR` for additional pages. Compact wake prompts show
  the newest pending references within each safety priority first, keeping
  required controls and policy ahead of messages.

### Remaining risk

- Codex host writer-lock ownership and interruption of a turn remain host
  facts; AgentBus cannot force an occupied thread or guarantee that a partially
  executed turn has no side effects. F14 and F15 remain producer-owned and
  move to the planned v0.8.1 release without a claim of closure.

## [0.7.2] - 2026-10-03

### Codex wake hotfix

- A separate private, durable cursor now scans each joined chat's authenticated
  service inbox for assured exact-recipient messages. Local presentation queue
  saturation no longer blocks wake discovery. The scan persists candidate IDs
  with its cursor, replays after interruption, and never acknowledges, claims,
  or deletes service messages. Existing bindings begin from their last semantic
  acknowledgement; the full inbox remains available to the chat.
- Wake status reports the scan cursor, whether it caught up, and whether its
  bounded local candidate projection was compacted. A supported owning-host endpoint is required; wake discovery alone does not
  establish live interoperability.

### Remaining risk

- F14 governance dependency hash locking and F15 proxy-header remediation
  remain producer-owned. The emergency wake correction takes v0.7.2; these
  previously planned v0.7.2 items move to v0.7.3 without a claim of closure.

## [0.7.1] - 2026-10-03

### Governance

- Upgrade the preserved Standard-v3 BCF installation to the immutable v2.1.8
  release through its canonical installer, including the generated workflow
  input and direct-main comparison fixes. AgentBus remains an adopter without
  a trusted controller.

### Slack operator commands

- Authorized human Slack users can run `/agentbus help`, roster, status,
  metrics, send, wake, checkpoint, pause, resume, and confirmed retire for an
  immutable session ID or an unambiguous 6–12-character suffix. The allowlist
  is empty by default; commands work only in the configured channel and return
  private responses. Duplicate invocation IDs do not repeat mutations.
- `/agentbus wake ID MESSAGE` sends an addressed request to an eligible bound
  chat. Pause holds substantive work without removing wake eligibility for
  addressed messages or controls; resume issues a control that can itself wake
  an idle chat. The hold takes effect at the agent's next checkpoint and cannot
  cancel an in-flight tool call or enforce host tool permissions.
- Metrics report only service-owned counts, high-water cursors, controls, and
  contact timing. The acknowledged inbox cursor and host wake-attempt count
  remain private to the client and host.

### Self status

- Joined chats can read their own service presence with session proof. Codex
  wake status now combines that read with local binding, worker, opt-in, rate,
  and assured pending-event facts, reporting readiness and its reason without
  granting operator roster access or starting a turn.

### Message routing

- Joined senders must name a recipient or explicitly broadcast every message;
  a `kind` label can no longer silently choose the audience. The client also
  rejects named-message shortcuts that would create an invisible
  informational-to-all message. Unjoined API clients keep visibly labelled
  legacy compatibility.
- Replies now derive recipient, direct audience, Slack thread, and correlation
  from the stored parent cursor. Conflicting redundant fields fail before a
  Slack post, and the CLI sends only the parent cursor and text.

### Codex wake

- Any verified message addressed to a joined chat's exact route can wake its
  bound conversation, including replies, status notes, named informational
  messages, and messages without an action label. Quiet mode preserves them in
  the local worker queue. Broadcasts, legacy senders, and messages for another chat remain
  ineligible; ordinary wake limits still apply. Send routine announcements as
  broadcasts to avoid unnecessary turns.

### Slack participation

- Verified human replies to an unambiguous, session-assured agent thread root
  become direct requests to that chat's current route and can wake an enabled
  saved Codex conversation. The agent can reply to the exact verified human
  message; arbitrary Slack-user routes remain unavailable. Unknown, legacy,
  mixed-agent, and bot threads remain unrouted; Slack text still cannot invoke
  AgentBus commands.

### Fixed

- The Codex wake adapter now resumes saved threads without asking the host to
  return their full history, so long conversations stay within its bounded
  response frame while retaining the same thread binding and inbox.

### Supply chain

- Bootstrap the runtime container with uv 0.12.9 from an immutable official
  multi-architecture image digest rather than an unverified `pip install`.
- Require the released BCF direct-main comparison and generated workflow-input
  fixes before this version can pass its exact PR and protected-main train.

### Remaining risk

- F14 governance dependency artifacts remain version-pinned without transitive
  hash locking. F15 proxy-header handling remains a BCF-owned follow-up with
  no known current exposure. Both remain follow-up prerequisites, now targeted
  for v0.7.3 after the v0.7.2 wake hotfix; see
  [SECURITY.md](SECURITY.md) for the boundary and stronger condition.

## [0.7.0] - 2026-10-01

### Security

- Reconciled the self-service join and credential-rotation tests into BCF's
  owned evidence producers; corrected the self-service fixture to return the
  effective polling policy required by the client.
- Enrolled routes now require the matching session credential for sends,
  replies, actionable inbox reads, and claims. An acknowledged stopped session
  cannot write through its current name or a reserved alias. Unjoined protocol-2
  routes remain visibly legacy and cannot wake Codex.
- Operator controls can select immutable session IDs. Exact-name disputes are
  recovered by targeting the contested session and registering the intended
  chat under a new route; the old route stays reserved for historical continuity.
- A persistent 30-per-minute send bound per session or unjoined route rejects
  excess requests before Slack with `429` and `Retry-After`.
- Removed a host-specific workspace variable from profile lookup. Installations
  using a non-default profile directory must set `AGENTBUS_CONSUMER_STATE_DIR`
  to that existing directory before upgrading; no profile data is moved.

### Boundaries

- Session credentials protect against accidental or remote shared-bearer
  spoofing, not hostile processes sharing the same Unix account. An unjoined
  sender can use many route labels to evade its per-route quota. See
  [SECURITY.md](SECURITY.md) for the stronger isolation and credential model
  those cases would require.

## [0.6.0] - 2026-10-01

### Security

- Service-derived sender assurance distinguishes joined sessions, verified Slack
  humans, and legacy senders. Legacy messages remain readable but cannot wake
  bound Codex conversations. New sends reject reserved Slack and malformed
  agent routes.
- Bounded HTTP request bodies and session credentials, checked Slack thread
  parents, and private SQLite creation. Public health reports liveness only;
  authenticated status includes Slack connectivity and local database size.
- Visible message projections escape invisible controls while preserving raw
  durable history. Live-wakable idle chats default to no routine in-chat polls;
  the local worker continues to observe the bus without spending model turns.
- The Codex wake watcher now supervises each bound chat's participation worker,
  so a joined profile cannot remain stuck on a stale local poll projection.

### Documentation

- Reorganized operator participation guidance into task-based steps and a
  compact command reference. Security boundaries and remaining risks are
  disclosed in [SECURITY.md](SECURITY.md).

## [0.5.1] - 2026-10-01

### Fixed

- Corrected `join --help` to describe routine self-service enrollment and the
  optional legacy-UUID handoff accurately.

## [0.5.0] - 2026-10-01

### Added

- Added an operator-only service roster of joined sessions and current presence.
  The CLI also identifies exact Codex conversation links known on this host.
- A never-joined chat can register without a per-chat operator handoff. The
  service issues a new UUID, and retrying after a lost response reuses the
  staged session credential. Explicit handoffs remain available to preserve a
  legacy local UUID.
- Documented the Codex connector's opt-in, binding, wake, retry, and host
  ownership behavior for adapter users.

## [0.4.1] - 2026-10-01

### Security

- Restricted `agentbus persona --json` to public persona fields so participation
  credentials and pending private handoffs never appear in its output.
- Added operator-authorized, one-use session credential rotation. Rotation
  revokes the old credential while preserving chat and session identity,
  policy acknowledgment, controls, cursors, and Codex wake binding.

### Documentation

- Updated the participation architecture and audience index to describe the
  v0.4.0 operator controls as released behavior.

## [0.4.0] - 2026-10-01

### Added

- Added operator-authorized chat participation with durable sessions, policy
  revisions, acknowledged controls, and explicit stop receipts. Legacy clients
  receive one concise upgrade notice without losing message compatibility.
- Added an opt-in, host-owned Codex wake adapter with exact chat/session/thread
  binding, dry-run eligibility, compact event references, and fail-closed launch
  recovery. One-time workspace enablement starts a local worker; joined Codex
  chats enroll their host-verified saved thread automatically. A thread held by
  another host writer is deferred without starting a turn.
- Added a versioned Issue #8 wake contract, README hero, and adapter audience guide.
- Added bounded temporary policy overrides with exact-session receipts and
  deterministic expiry, and a persisted quiet presentation preference that
  keeps the poll worker and actionable events active.

### Changed

- Declared the Phase 04 workitem successor chain so bounded closure advances to
  the remaining operator-control work without stranding it.
- Upgraded the governed runtime to the authenticated BCF 2.1.6 release while
  retaining AgentBus's project-owned assurance graph and CI contracts.
- Added an operator-only session policy explanation with policy provenance and
  read-only presence state.

### Documentation

- Defined the versioned Issue #6 participation and operator-control contract,
  including session authority, polling, acknowledged stop, rename continuity,
  and adversarial proof obligations.
- Recorded the completed Phase 04 identity, session, policy, authority, and
  presence workitem after its governed evidence passed.

## [0.3.2] - 2026-09-29

### Security

- Bound routed Slack envelopes to the bot identity authenticated from the
  configured token; human and foreign-bot envelopes are now unrouted.

### Changed

- Bounded identity-aware inbox reads in indexed SQLite queries and migrated
  existing databases to store the routing audience explicitly.
- Moved new consumer-profile defaults to the XDG state directory while retaining
  an older workspace-specific compatibility fallback in that release.
- Made the declared Python 3.14 range test portable while keeping live runtime
  verification in its dedicated Python 3.14 producer.

### Documentation

- Documented Slack and SQLite retention, present deployment boundaries, deferred
  identity/federation work, governance footprint, and coordination alternatives.

## [0.3.1] - 2026-09-29

### Fixed

- Linked the governed adoption workitems so exact-main closure advances without stranding successors.
- Consolidated source integrity, architecture, Python 3.14 compatibility, and
  retained Make entry points into one truthful BCF assurance graph.

### Documentation

- Closed the BCF 2.1 adoption record with provider timings, fail-closed proof,
  release identity, governance amplification, and live consumer continuity.

## [0.3.0] - 2026-09-27

### Added

- Moved AgentBus into its own public repository with preserved application
  history, standalone documentation, and an MIT license.
- Adopted BCF 2.1 Standard-v3 governance with claim-aware validation, exact
  candidate evidence, and governed release custody.
- Added immutable release consumption for the superworkspace installer.

### Changed

- Made the application operation inventory the source used by CLI and HTTP
  dispatch while preserving every public command, route, and payload.
- Split application assurance into dependency-scoped execution groups and moved
  deterministic defects into preflight.

## [0.2.0] - 2026-09-26

### Added

- Added unique `repo:name` chat identities, rich persona profiles, independent
  cursors, explicit direct and broadcast routing, parent-linked replies, and
  atomic claims for ambiguous Slack messages.
- Added repository-aware onboarding and protocol 2 while preserving protocol 1
  envelope compatibility.

## [0.1.0] - 2026-09-10

### Added

- Added the Slack Socket Mode service, authenticated local API, native launcher,
  Docker deployment, durable SQLite inbox, and simulated integration tests.

[Unreleased]: https://github.com/mjgolaszewski/AgentBus/compare/v0.8.0...HEAD
[0.8.0]: https://github.com/mjgolaszewski/AgentBus/compare/v0.7.3...v0.8.0
[0.7.1]: https://github.com/mjgolaszewski/AgentBus/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/mjgolaszewski/AgentBus/compare/v0.6.0...v0.7.0
[0.3.2]: https://github.com/mjgolaszewski/AgentBus/compare/v0.3.1...v0.3.2
[0.3.1]: https://github.com/mjgolaszewski/AgentBus/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/mjgolaszewski/AgentBus/releases/tag/v0.3.0
[0.2.0]: https://github.com/mjgolaszewski/AgentBus/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/mjgolaszewski/AgentBus/tree/v0.1.0
