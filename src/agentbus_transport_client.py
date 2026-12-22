"""Configuration and HTTP transport for the AgentBus command-line client."""

from __future__ import annotations

import json
import os
import re
import shlex
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import AbstractHTTPHandler, HTTPRedirectHandler, HTTPSHandler, Request, build_opener
from uuid import UUID


class ClientError(Exception):
    def __init__(self, message, *, status=None, recovery_code=None, acceptance='unknown', request_id=None,
                 diagnostic_code='client_failure', recovery_hint=None):
        self.status = status
        self.recovery_code = recovery_code
        self.acceptance = acceptance
        self.request_id = request_id
        self.diagnostic_code = diagnostic_code
        self.recovery_hint = recovery_hint
        super().__init__(message)

    def with_context(self, message, *, request_id=None):
        return ClientError(message, status=self.status, recovery_code=self.recovery_code,
                           acceptance=self.acceptance, request_id=request_id or self.request_id,
                           diagnostic_code=self.diagnostic_code, recovery_hint=self.recovery_hint)


def recovery_guidance(path, status, *, request_id=None, recovery_code=None):
    """Local, fixed guidance: untrusted service text never enters diagnostics."""
    if recovery_code == 'reply_claim_required':
        action = ('Unrouted Slack message requires a claim. Check original custody and thread scope. Only if '
                  'responsible and still eligible, run agentbus claim --identity ROUTE --cursor CURSOR using '
                  'the same profile and public reply parent cursor. Confirm ownership before replying. '
                  'Stop if expired or claimed by someone else.')
    elif recovery_code in {'reply_thread_expired', 'unsupported_slack_target'}:
        action = ('The Slack thread or reply window expired. This unrouted follow-up is attention-only. '
                  'Run agentbus attention --identity ROUTE to inspect expired_root_cursor and review_parent_cursor. '
                  'Check the same conversation before using reply --to-cursor. A recent child does not renew the root. '
                  if recovery_code == 'reply_thread_expired' else 'Standalone sends to Slack user IDs are unsupported. ')
        action += ('Check original custody before responding. Do not retry this target. Reply to an authorized '
                   'routed message from the same operator or ask them to start a fresh request with their Slack send command.')
    elif path.startswith('/v1/publications'):
        action = ('Check this profile, policy and STOP controls. Ask the destination-policy custodian to verify your exact author route and source channel; '
                  'ordinary enrollment or rename does not grant publishing permission. Receipt lookup requires '
                  'the original owning session; unavailable does not prove nonacceptance.') if status == 403 else (
                  'Inspect update-status using the original profile and request UUID; ask the publication custodian '
                  'to resolve unavailable or conflicting custody before any retry.')
        if status == 403 and path.startswith('/v1/publications/'):
            action = ('Receipt lookup requires the original owning session, channel and inbox. Check the existing '
                      'profile and ask the publication custodian to inspect original custody; unavailable does not '
                      'prove nonacceptance. Do not borrow the previous author’s credentials or create a replacement post.')
    elif status in {401, 403, 423}:
        action = ('Check this profile’s enrollment, current policy and STOP controls; ask the operator to review '
                  'authorization. Do not borrow credentials or enroll a replacement identity to bypass denial.')
    elif status in {409, 410} and re.fullmatch(r'/v1/messages/[0-9]+/claim', path):
        action = ('Stop before acting. The claim may conflict or be outside its pickup window. '
                  'Run agentbus attention --identity ROUTE and check ownership. Ask the operator for '
                  'a fresh routed send if expired. Never displace another claimant.')
    elif status in {409, 410}:
        action = ('Inspect the original same-session receipt and retained request epoch; ask the service custodian '
                  'to resolve conflicting or retired state. Missing history does not prove nonacceptance.')
    elif status == 429:
        action = 'Honor bounded policy backoff and any valid retry delay; preserve the original request identity.'
    elif status == 413:
        action = 'Check the bounded text and encoded-envelope limits in installed help; preserve any original staged request.'
    elif status == 404:
        action = ('Use the original exact session and receipt locator; an unavailable resource may be unknown, '
                  'foreign or outside retained history. It does not prove historical nonacceptance. '
                  'Check capabilities and ask the custodian before replacing uncertain work.')
    elif status >= 500:
        action = 'Use bounded policy backoff and report the failure to the service custodian; do not resend blindly.'
    elif status in {400, 404, 422, 426}:
        action = 'Check installed command help and server capabilities; preserve any original staged request.'
    else:
        action = 'Check service status and installed command help; ask the service custodian if the error persists.'
    if request_id:
        command = 'update-status' if path.startswith('/v1/publications') else 'message-status'
        action += (f' Original request {request_id}; use agentbus {command} with the same --identity and '
                   '--message-id. Preserve stage, payload and epoch; acceptance remains unknown from this error.')
    return action


def local_prefix(values: dict[str, str], *, required: bool = False) -> str | None:
    prefix = values.get("AGENTBUS_LOCAL_PREFIX", "")
    if not prefix:
        if required:
            raise ClientError("Set AGENTBUS_LOCAL_PREFIX before creating a chat identity.")
        return None
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", prefix) or prefix in {"slack", "all"}:
        raise ClientError("AGENTBUS_LOCAL_PREFIX must be lowercase letters, digits, or hyphens, start with a letter, and be at most 32 characters; slack and all are reserved.")
    return prefix


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class DeferredHTTPSHandler(HTTPSHandler):
    """Load default TLS trust only when this request actually uses HTTPS."""

    def __init__(self):
        AbstractHTTPHandler.__init__(self)

    def https_open(self, request):
        # A fresh standard handler preserves certificate/hostname verification,
        # proxy tunnels and current trust settings, without a shared TLS cache.
        return HTTPSHandler().https_open(request)


def configuration(*, include_operator: bool = False) -> tuple[Path, dict[str, str]]:
    source = Path(__file__).resolve().parent
    default_project = next(
        (candidate for candidate in (source, source.parent)
         if (candidate / "pyproject.toml").is_file()),
        source,
    )
    project = Path(os.environ.get("AGENTBUS_PROJECT_DIR", str(default_project))).resolve()
    config = Path(os.environ.get("AGENTBUS_CONFIG", str(project / ".env"))).expanduser()
    values: dict[str, str] = {}
    if config.is_file():
        for number, line in enumerate(config.read_text().splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:]
            key, separator, value = line.partition("=")
            key = key.strip()
            if not separator or not key.startswith("AGENTBUS_") or not key.replace("_", "").isalnum():
                raise ClientError(f"Invalid AgentBus setting at {config}:{number}")
            if key == "AGENTBUS_OPERATOR_TOKEN" and not include_operator:
                continue
            try:
                parts = shlex.split(value, comments=True)
            except ValueError:
                raise ClientError(f"Invalid quoting at {config}:{number}") from None
            if len(parts) > 1:
                raise ClientError(f"Quote values containing spaces at {config}:{number}")
            values[key] = parts[0] if parts else ""
    values.update(os.environ)
    if not include_operator:
        values.pop("AGENTBUS_OPERATOR_TOKEN", None)
    # Existing checkout state retains its location. Fresh installations use a
    # writable per-user directory instead of assuming the source tree is writable.
    legacy_state = project / ".state"
    xdg_state = Path(values.get("XDG_STATE_HOME", "~/.local/state")).expanduser() / "agentbus"
    values.setdefault("AGENTBUS_STATE_DIR", str(
        legacy_state if legacy_state.is_dir() and not legacy_state.is_symlink() else xdg_state
    ))
    values.setdefault("AGENTBUS_DB_PATH", str(Path(values["AGENTBUS_STATE_DIR"]) / "messages.sqlite3"))
    values.setdefault("AGENTBUS_HOST", "127.0.0.1")
    values.setdefault("AGENTBUS_PORT", "8766")
    values.setdefault("AGENTBUS_URL", f"http://127.0.0.1:{values['AGENTBUS_PORT']}")
    return project, values


def api(values: dict[str, str], path: str, payload: dict | None = None, *,
        bearer_token: str | None = None, session_token: str | None = None,
        timeout_seconds: float | None = None, delivery_key: str | None = None, inbox_id: str | None = None,
        delivery_epoch: str | None = None, publication_key: str | None = None,
        publication_epoch: str | None = None, poll_counts=None) -> dict:
    token = bearer_token if bearer_token is not None else values.get("AGENTBUS_API_TOKEN", "")
    if path != "/healthz" and not token:
        raise ClientError("Set AGENTBUS_API_TOKEN in the environment or AgentBus .env file.")
    base = values["AGENTBUS_URL"].rstrip("/")
    try:
        parsed = urlsplit(base)
        valid = parsed.scheme in {"http", "https"} and parsed.hostname and parsed.port != 0
    except ValueError:
        raise ClientError("AGENTBUS_URL is not a valid HTTP(S) service URL.") from None
    if not valid or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ClientError("AGENTBUS_URL must be an HTTP(S) service URL without embedded credentials.")
    if parsed.scheme == "http" and parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ClientError("Use HTTPS for a remote AgentBus URL; HTTP is supported on loopback only.")
    body = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"}
    if poll_counts is not None and path.endswith("/check-in"):
        headers["X-AgentBus-Poll-Counts"] = ",".join(str(n) for n in poll_counts)
    headers["X-AgentBus-Client-Capabilities"] = "participation-v1"
    headers['X-AgentBus-Lifecycle-Version'] = '1'
    if token and path != "/healthz":
        headers["Authorization"] = f"Bearer {token}"
    if session_token is not None:
        headers["X-AgentBus-Session-Token"] = session_token
    if inbox_id is not None:
        headers["X-AgentBus-Inbox-ID"] = inbox_id
    if delivery_key is not None:
        try:
            if str(UUID(delivery_key)) != delivery_key:
                raise ValueError()
        except ValueError:
            raise ClientError('Durable request identity must be a canonical UUID.') from None
        if path != '/v1/messages' or values.get('_AGENTBUS_DELIVERY_VERSION') not in {'1','2'} or not session_token:
            raise ClientError('Durable delivery requires fresh server capability and a joined session.')
        headers['X-AgentBus-Delivery-Version'] = '2' if delivery_epoch is not None else '1'
        if delivery_epoch is not None:
            if values.get('_AGENTBUS_DELIVERY_VERSION') != '2' or not re.fullmatch('[0-9a-f]{64}', delivery_epoch):
                raise ClientError('Lifecycle delivery requires a verified original request epoch.')
            headers['X-AgentBus-Request-Epoch'] = delivery_epoch
        headers['Idempotency-Key'] = delivery_key
    if publication_key is not None:
        try:
            if str(UUID(publication_key)) != publication_key:
                raise ValueError()
        except (ValueError, TypeError, AttributeError):
            raise ClientError('Publication identity must be a canonical UUID.') from None
        if (path != '/v1/publications' or not session_token or not inbox_id or delivery_key is not None
                or not isinstance(publication_epoch, str) or not re.fullmatch('[0-9a-f]{64}', publication_epoch)):
            raise ClientError('Publication requires its original scoped request epoch.')
        headers['Idempotency-Key'] = publication_key
        headers['X-AgentBus-Request-Epoch'] = publication_epoch
    elif publication_epoch is not None:
        raise ClientError('Publication epoch requires the original request identity.')
    receipt_key = None
    if path.startswith(('/v1/publications/', '/v1/requests/')):
        candidate = path.split('/')[3]
        try:
            if str(UUID(candidate)) == candidate:
                receipt_key = candidate
        except ValueError:
            pass
    request = Request(base + path, data=body, headers=headers)
    try:
        with build_opener(NoRedirects, DeferredHTTPSHandler).open(
            request, timeout=timeout_seconds or (3 if path == "/healthz" else 35)
        ) as response:
            if path == '/v1/info':
                values.pop('_AGENTBUS_DELIVERY_VERSION', None)
                advertised = response.headers.get('X-AgentBus-Delivery-Version')
                if advertised in {'1','2'}:
                    values['_AGENTBUS_DELIVERY_VERSION'] = advertised
            if delivery_key is not None and (response.status != 202 or
                    response.headers.get('X-AgentBus-Delivery-Version') != headers['X-AgentBus-Delivery-Version'] or
                    response.headers.get('Idempotency-Key') != delivery_key):
                hint = recovery_guidance(path, 503, request_id=delivery_key)
                raise ClientError('Server did not confirm the negotiated durable acceptance; do not resend blindly. ' + hint,
                                  request_id=delivery_key, diagnostic_code='acceptance_unconfirmed', recovery_hint=hint)
            result = json.load(response)
            if publication_key is not None and (response.status != 202 or not isinstance(result, dict)
                    or result.get('request_id') != publication_key):
                hint = recovery_guidance(path, 503, request_id=publication_key)
                raise ClientError('Publication acceptance is uncertain; inspect the original request receipt. ' + hint,
                                  request_id=publication_key, diagnostic_code='acceptance_unconfirmed', recovery_hint=hint)
            return result
    except HTTPError as exc:
        failure_headers = exc.headers
        if failure_headers is None:
            from email.message import Message
            failure_headers = Message()
        retry = failure_headers.get("Retry-After")
        retry = retry if retry and re.fullmatch(r'[0-9]{1,6}', retry) else None
        suffix = f"; retry after {retry} seconds" if retry else ""
        claimant = failure_headers.get("X-AgentBus-Claimed-By")
        if exc.code == 409 and claimant and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}", claimant):
            suffix += f"; already claimed by {claimant}"
        # Accept only this fixed recovery code on the enrollment response. Never
        # print upstream/proxy bodies or arbitrary header values.
        recovery_code = ("enrollment_request_expired" if path == "/v1/sessions" and exc.code == 403
                         and payload is not None and payload.get("approval_request_id")
                         and failure_headers.get("X-AgentBus-Recovery-Code") == "enrollment_request_expired" else None)
        if (exc.code == 503 and path in {'/v1/messages', '/v1/federation/messages'}
                and failure_headers.get('X-AgentBus-Recovery-Code') == 'federation_custody_capacity'):
            recovery_code = 'federation_custody_capacity'
            suffix += '; federation custody row limit reached; operator capacity review required'
        if exc.code == 404 and re.fullmatch(r'/v1/messages/[0-9]{1,19}/outcome', path):
            try:
                raw = exc.read(4097)
                detail = json.loads(raw).get('detail') if len(raw) <= 4096 else None
                if isinstance(detail, dict) and detail.get('code') == 'lifecycle_disabled':
                    recovery_code = 'lifecycle_disabled'
                    suffix += '; recipient lifecycle is disabled; use the original UUID for authored message-status lookup'
            except (AttributeError, OSError, ValueError, TypeError, RecursionError):
                pass
        key = publication_key or delivery_key or receipt_key
        if path == '/v1/messages' and isinstance(payload, dict):
            hint_code = failure_headers.get('X-AgentBus-Recovery-Code')
            parent = payload.get('reply_to_cursor')
            if exc.code == 409 and type(parent) is int and parent > 0 \
                    and hint_code in {'reply_thread_expired', 'reply_claim_required'}:
                recovery_code = hint_code
            elif (exc.code == 422 and parent is None and hint_code == 'unsupported_slack_target'
                  and str(payload.get('recipient')).startswith('slack:')):
                recovery_code = 'unsupported_slack_target'
        guidance = recovery_guidance(path, exc.code, request_id=key, recovery_code=recovery_code)
        if recovery_code == 'lifecycle_disabled':
            guidance = ('Recipient lifecycle is disabled; use message-status with the original authored UUID '
                        'and same profile. No recipient handling or execution is inferred. ' + guidance)
        code = recovery_code or ({401: 'authentication_required', 403: 'scope_unavailable',
            409: 'request_conflict', 410: 'retained_state_unavailable', 422: 'request_invalid',
            423: 'participation_stopped', 426: 'capability_upgrade_required', 429: 'rate_limited'}
            .get(exc.code, 'service_unavailable' if exc.code >= 500 else 'request_failed'))
        raise ClientError(f"AgentBus returned HTTP {exc.code}{suffix}. [{code}] {guidance}", status=exc.code,
                          recovery_code=recovery_code, request_id=key, diagnostic_code=code,
                          recovery_hint=guidance) from None
    except (URLError, TimeoutError):
        key = publication_key or delivery_key or receipt_key
        guidance = recovery_guidance(path, 503, request_id=key)
        raise ClientError('Cannot reach AgentBus. Check `agentbus status` and AGENTBUS_URL. '
                          + guidance, request_id=key, diagnostic_code='transport_unavailable',
                          recovery_hint=guidance) from None
    except (ValueError, UnicodeDecodeError):
        key = publication_key or delivery_key or receipt_key
        guidance = recovery_guidance(path, 503, request_id=key)
        raise ClientError('AgentBus returned invalid JSON. Check AGENTBUS_URL. ' + guidance,
                          request_id=key, diagnostic_code='invalid_service_response', recovery_hint=guidance) from None


def profile_session_token(profile: dict) -> str | None:
    """Use the private joined credential automatically; a local label alone is legacy."""
    session = profile.get("participation")
    if not isinstance(session, dict):
        return None
    token = session.get("session_secret")
    return token if isinstance(token, str) and token else None
