"""Resolve service-owned channel authority before data lookup or projection."""
from __future__ import annotations

from typing import Annotated, Literal

from fastapi import Header, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from src.agentbus_participation_store_service import StoppedMessageSession

IDENTIFIER=r'^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$'
SLACK_TS=r'^[0-9]{1,20}\.[0-9]{1,20}$'


class ClaimRequest(BaseModel):
    identity: str = Field(pattern=IDENTIFIER)


class ReplyContext(BaseModel):
    state: Literal["unclaimed", "claimed_here", "claimed_elsewhere", "expired"]
    expired_root_cursor: int | None = Field(default=None, gt=0, exclude_if=lambda value: value is None)
    review_parent_cursor: int | None = Field(default=None, gt=0, exclude_if=lambda value: value is None)


async def http_error(request, exc):
    """Keep existing HTTP bodies/statuses; add fixed runtime recovery context."""
    code = (exc.headers or {}).get('X-AgentBus-Recovery-Code')
    if code == 'reply_thread_expired':
        action = ('Preserve the UUID and stage. Check message-status, then run agentbus attention --identity ROUTE '
                  'to review same-thread parents. Do not retry the expired target. Ask the operator to start a new Slack send.')
    elif code == 'reply_claim_required':
        action = ('Check original custody first. If responsible, run agentbus claim --identity ROUTE --cursor CURSOR '
                  'with the public parent cursor. Confirm ownership before replying.')
    elif code == 'unsupported_slack_target':
        action = 'Check original custody. Use an authorized reply parent or request a fresh operator send.'
    elif code == 'enrollment_request_expired':
        action = 'Exact enrollment request expired. Preserve its stage; use join --new-enrollment-request for fresh human approval in the intended channel. Do not replace the session secret.'
    elif code == 'federation_custody_capacity':
        action = 'Preserve original UUID and stage; ask the custodian to review eligible versus pinned federation custody and recovery headroom. Do not delete custody, reset checkpoints or raise limits yourself.'
    elif isinstance(exc.detail, dict) and exc.detail.get('code') == 'lifecycle_disabled':
        action = 'Recipient lifecycle is disabled; inspect authored custody using the original UUID and exact same session. No recipient handling or execution is inferred.'
    elif exc.status_code in {401, 403, 423}:
        action = 'Check the original profile, session, channel, inbox, policy and STOP controls; ask the operator. Do not borrow credentials or reenroll to bypass denial.'
        if request.url.path.startswith('/v1/publications'):
            action += ' Publication needs exact destination-author policy; receipt recovery still requires its original session.'
    elif exc.status_code == 409 and request.url.path.endswith('/claim'):
        action = 'Stop before acting. Check ownership and expiry with agentbus attention --identity ROUTE. Ask the operator for a fresh send if expired.'
    elif exc.status_code in {404, 409, 410}:
        action = 'Inspect original same-session receipts and retain UUID, payload, epoch and staging. Unavailable or conflicting history does not prove nonacceptance; do not create a replacement retry.'
    elif exc.status_code == 429 or exc.status_code >= 500:
        action = 'Inspect original custody, honor bounded policy backoff and ask the service custodian. Do not reset checkpoints, delete custody or resend blindly.'
    else:
        action = 'Check installed command help, request bounds and matching capabilities; preserve any original staged request before changing inputs.'
    return JSONResponse(status_code=exc.status_code, content={'detail':exc.detail},
        headers={**(exc.headers or {}), 'X-AgentBus-Acceptance':'unknown', 'X-AgentBus-Recovery-Action':action})


def resolve_principal(request, route=None, token=None, *, info=False, receipt_recovery=False):
    if any(key in request.query_params for key in ('channel','channel_id')) or request.headers.get('X-AgentBus-Channel'):
        raise HTTPException(422,'Agent channel selection is not supported')
    token=token if token is not None else request.headers.get('X-AgentBus-Session-Token')
    try:
        principal=request.app.state.store.channels.principal(token,route,allow_joining=info,receipt_recovery=receipt_recovery)
    except StoppedMessageSession:
        raise HTTPException(423,'Session is stopped') from None
    except PermissionError:
        raise HTTPException(403,'Matching session scope required') from None
    assertion=request.headers.get('X-AgentBus-Inbox-ID')
    if (assertion is None and not info) or (assertion is not None and assertion!=principal.inbox_id):
        raise HTTPException(403,'Matching session scope required')
    if not info and request.app.state.store.lifecycle.enabled and request.headers.get('X-AgentBus-Lifecycle-Version') != '1':
        raise HTTPException(426,'Lifecycle-capable client required; refresh the client before accessing messages')
    request.scope["agentbus_access_scope"] = {key: getattr(principal, key) for key in ("session_id", "chat_id", "channel", "inbox_id")}
    return principal


def serialize_message(store,channel,message):
    result=message.model_dump()
    result['cursor']=store.channels.public_cursor(channel,message.cursor)
    if message.reply_to_cursor is not None:
        result['reply_to_cursor']=store.channels.public_cursor(channel,message.reply_to_cursor)
    return result


def serialize_page(store,channel,page,after=0):
    result={'messages':[serialize_message(store,channel,m) for m in page.messages],
        'next_cursor':max(after,store.channels.public_cursor(channel,page.messages[-1].cursor)) if page.has_more
            else max(after,store.channels.high_water(channel)), 'has_more':page.has_more}
    if store.lifecycle.enabled:
        result['retired_history']=store.retention.has_retired_positions(channel, after, result['next_cursor'])
    return result


def api_read(request:Request,after:Annotated[int,Query(ge=0)]=0,
             recipient:Annotated[str|None,Query(pattern=IDENTIFIER)]=None,
             limit:Annotated[int,Query(ge=1,le=200)]=100,
             thread_ts:Annotated[str|None,Query(pattern=SLACK_TS)]=None,
             attention:bool=False):
    principal=resolve_principal(request)
    store=request.app.state.store
    with store.snapshot():
        page=store.read(principal.channel,store.channels.after_cursor(principal.channel,after),recipient,limit,thread_ts)
        result=serialize_page(store,principal.channel,page,after)
        if attention:
            from src.agentbus_reply_policy_service import attention_hints
            attention_hints(store, principal, page, result, request.app.state.settings.slack_operator_user_ids)
        return result


def api_info(request:Request,response:Response):
    principal=resolve_principal(request,info=True)
    store=request.app.state.store
    response.headers['X-AgentBus-Delivery-Version']='2' if store.lifecycle.enabled else '1'
    result={'protocol_version':2,'chat_id':principal.chat_id,'session_id':principal.session_id,'inbox_id':principal.inbox_id,'channel':principal.channel,
        'high_water_cursor':request.app.state.store.channels.high_water(principal.channel),
        'features':['profiles','stateless-cursors','explicit-routing','parent-replies','session-required',
                    'attention-reply-context-v1','mailbox-search-v1','channel-isolation-v1','channel-local-cursors-v1','authored-request-outcome-v1','mandatory-announcements-v1','slack-enrollment-approval-v1']}
    from src.agentbus_recovery_contact_service import contact_snapshot
    result['recovery_contact']=contact_snapshot(request.app.state.settings,store,principal.channel)
    publications = getattr(request.app.state, "publications", None)
    if publications is not None:
        result["features"].append("client-publication-v1")
        result["publication"] = {"version": 1, "request_epoch": publications.request_epoch(principal.channel)}
    if request.app.state.settings.a2a_enabled:
        result["features"].append("local-a2a-mailbox-v1")
    if store.lifecycle.enabled:
        epoch=store.lifecycle.epoch(principal.channel)
        result['features'].append('message-lifecycle-v1')
        result['lifecycle']={'version':1,'request_epoch':epoch['epoch'] if epoch else None,
                             'pickup_seconds':store.lifecycle.policy.pickup_seconds}
    return result


def api_inbox(request:Request,identity:Annotated[str,Query(pattern=IDENTIFIER)],
              after:Annotated[int,Query(ge=0)]=0,limit:Annotated[int,Query(ge=1,le=200)]=100,
              thread_ts:Annotated[str|None,Query(pattern=SLACK_TS)]=None,context:bool=False,
              x_agentbus_session_token:Annotated[str|None,Header()]=None):
    principal=resolve_principal(request,identity,x_agentbus_session_token)
    store=request.app.state.store
    with store.snapshot():
        page=store.inbox(principal.channel,identity,store.channels.after_cursor(principal.channel,after),limit,thread_ts,context)
        return serialize_page(store,principal.channel,page,after)


def claim_message(request,cursor,claim,token):
    principal=resolve_principal(request,claim.identity,token)
    store=request.app.state.store
    internal=store.channels.internal_cursor(principal.channel,cursor)
    if internal is None:
        raise HTTPException(404,'Message not found')
    try:
        result=store.claim(principal.channel,internal,claim.identity,session_token=token)
    except StoppedMessageSession:
        raise HTTPException(423,'Session is stopped') from None
    except PermissionError:
        raise HTTPException(403,'Matching session scope required') from None
    except KeyError:
        raise HTTPException(404,'Message not found') from None
    except ValueError:
        raise HTTPException(409,'Message cannot be claimed') from None
    if result.identity!=claim.identity:
        raise HTTPException(409,'Message already claimed',headers={'X-AgentBus-Claimed-By':result.identity})
    return {**result.model_dump(),'cursor':cursor}


def require_target(store,channel,message,bridge=None):
    if message.recipient=='all':
        return
    if message.recipient.startswith('slack:') and message.reply_to_cursor is not None:
        parent=store.message(channel,message.reply_to_cursor)
        if parent is not None and parent.sender==message.recipient and parent.sender_assurance=='slack-human':
            return
    if store.channels.local_target(channel,message.recipient):
        return
    from src.agentbus_message_assurance_service import route_parts
    parts=route_parts(message.recipient)
    if bridge is not None and bridge.channel==channel and parts and any(
            binding.route_prefix==parts[0] and binding.route_prefix!=bridge.identity.route_prefix for binding in bridge.bindings.values()):
        return
    raise HTTPException(403,'Destination unavailable in this scope')


def provider_message(store, channel, message):
    if message.reply_to_cursor is None:
        return message
    return message.model_copy(update={'reply_to_cursor':store.channels.public_cursor(channel,message.reply_to_cursor)})


def assert_session_scope(request,session_id,secret):
    if any(key in request.query_params for key in ('channel','channel_id')) or request.headers.get('X-AgentBus-Channel'):
        raise HTTPException(422,'Agent channel selection is not supported')
    if not secret or len(secret)>512:
        raise HTTPException(403,'Matching session scope required')
    store=request.app.state.store
    try:
        session=store.participation.authorize_session(session_id,secret)
        channel=store.channels.channel_for_chat(session['chat_id'])
        inbox=store.channels.inbox_id(channel)
    except (PermissionError,KeyError):
        raise HTTPException(403,'Matching session scope required') from None
    if request.headers.get('X-AgentBus-Inbox-ID')!=inbox:
        raise HTTPException(403,'Matching session scope required')
    request.scope['agentbus_access_scope'] = {'session_id':session_id,'chat_id':session['chat_id'],'channel':channel,'inbox_id':inbox}
