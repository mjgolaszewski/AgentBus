"""Validate reply and Slack thread ancestry before any external post."""

from __future__ import annotations

from src.agentbus_message_lifecycle_service import LifecycleRejected


class MissingReplyClaim(PermissionError):
    """An unrouted human message needs a matching claim."""


class ExpiredReplyThread(PermissionError):
    """An unrouted human response has a conclusively expired root."""


def expired_root(store, channel, parent):
    """Require the actual root in this channel and a nonempty, fully expired cohort."""
    root = store.message_by_ts(channel, parent.thread_ts) if parent.thread_ts else None
    if root and not root.thread_ts and store.lifecycle.all_targets_expired(channel, root.cursor):
        return store.channels.public_cursor(channel, root.cursor)
    return None


def _live(store, principal, item):
    try:
        store.lifecycle.require_live_parent(principal.channel, item.cursor, principal.route)
    except LifecycleRejected:
        return False
    return True


def _operator(item, operators):
    return (item.sender_assurance == 'slack-human' and item.sender.startswith('slack:')
            and item.sender.removeprefix('slack:') in operators)


def _owns_parent(store, principal, item):
    if item.audience == 'unrouted':
        route = store.claimant(principal.channel, item.cursor)
    elif item.audience == 'direct':
        route = item.recipient
    else:
        return False
    return bool(route and store.participation.same_chat(route, principal.route))


def attention_hints(store, principal, page, result, operators):
    """Snapshot only. Follow at most one ancestry edge per sampled row."""
    channel = principal.channel
    notices = [m for m in page.messages if m.audience == 'unrouted'][-20:]
    if not notices or not operators:
        return
    rows = {row['cursor']: row for row in result['messages']}
    parents: dict[tuple[str, str], set[int]] = {}
    threads = set()
    for ts in {item.thread_ts for item in notices if item.thread_ts}:
        root = store.message_by_ts(channel, ts)
        if root and not root.thread_ts:
            threads.add(ts)
    seen = set()
    for message in reversed(page.messages):
        if not message.thread_ts or message.thread_ts not in threads:
            continue
        parent = message
        if message.sender_assurance == 'session':
            ref = message.reply_to_cursor
            if not ref or ref in seen or message.sender != principal.route:
                continue
            seen.add(ref)
            parent = store.message(channel, ref)
            if not parent or parent.sender != message.recipient or parent.thread_ts != message.thread_ts:
                continue
        if not _operator(parent, operators):
            continue
        if _owns_parent(store, principal, parent) and _live(store, principal, parent):
            key = (parent.thread_ts, parent.sender)
            parents.setdefault(key, set()).add(parent.cursor)

    for item in notices:
        if not _operator(item, operators):
            continue
        hint = {}
        root = expired_root(store, channel, item)
        if root is not None:
            hint['expired_root_cursor'] = root
        owner = store.claimant(channel, item.cursor)
        if not _live(store, principal, item):
            hint['state'] = 'expired'
        elif owner:
            hint['state'] = 'claimed_here' if _owns_parent(store, principal, item) else 'claimed_elsewhere'
        else:
            hint['state'] = 'unclaimed'
        if hint['state'] != 'claimed_elsewhere' and item.thread_ts in threads:
            history = parents.get((item.thread_ts, item.sender), ())
            candidate = max((ref for ref in history if ref < item.cursor), default=None)
            if hint['state'] == 'claimed_here':
                candidate = item.cursor
            if candidate:
                hint['review_parent_cursor'] = store.channels.public_cursor(channel, candidate)
        rows[store.channels.public_cursor(channel, item.cursor)]['reply_context'] = hint


def derive_reply_fields(store, channel: str, message) -> None:
    """Let the durable parent own reply routing, not duplicated caller fields."""
    if message.reply_to_cursor is None:
        return
    parent = store.message(channel, message.reply_to_cursor)
    if parent is None:
        raise KeyError(message.reply_to_cursor)
    derived = {
        "recipient": parent.sender,
        "audience": "direct",
        "thread_ts": parent.thread_ts or parent.slack_ts or None,
        "correlation_id": parent.correlation_id,
    }
    for field, value in derived.items():
        if field in message._authored_fields and getattr(message, field) != value:
            raise ValueError(f"reply {field} conflicts with the durable parent")
        setattr(message, field, value)
    message.check_text()


def validate_reply(store, channel: str, message) -> None:
    if message.thread_ts is not None and store.message_by_ts(channel, message.thread_ts) is None:
        raise ValueError("thread parent is unknown to this inbox")
    if message.reply_to_cursor is None:
        return
    parent = store.message(channel, message.reply_to_cursor)
    if parent is None:
        raise KeyError(message.reply_to_cursor)
    if message.thread_ts is not None and message.thread_ts not in {parent.slack_ts, parent.thread_ts}:
        raise ValueError("reply cursor belongs to a different Slack thread")
    same_chat = store.participation.same_chat
    claimant = store.claimant(channel, parent.cursor) if parent.audience == "unrouted" else None
    allowed = same_chat(parent.sender, message.sender) or parent.audience == "broadcast" or \
              (parent.audience in {"direct", "informational"} and
               same_chat(parent.recipient, message.sender)) or \
              (parent.audience == "unrouted" and
               claimant is not None and
               same_chat(claimant, message.sender))
    if not allowed:
        if (parent.audience == "unrouted" and claimant is None
                and parent.sender_assurance == "slack-human"):
            if expired_root(store, channel, parent) is not None:
                raise ExpiredReplyThread("Unrouted Slack reply on an expired thread; request a fresh routed message.")
            with store._lock:
                try:
                    store.lifecycle.require_live_parent(channel, parent.cursor, message.sender)
                except LifecycleRejected as exc:
                    if exc.status == 410:
                        raise ExpiredReplyThread("Slack reply window expired; request a fresh routed message.") from None
                    raise
            raise MissingReplyClaim("Claim this unrouted message only if responsible and still eligible.")
        raise PermissionError("sender is not an intended responder for the parent message")
    if not same_chat(message.recipient, parent.sender) or message.audience != "direct":
        raise ValueError("replies must be direct messages to the parent sender")
