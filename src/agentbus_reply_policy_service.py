"""Validate reply and Slack thread ancestry before any external post."""

from __future__ import annotations

from src.agentbus_message_lifecycle_service import LifecycleRejected


class MissingReplyClaim(PermissionError):
    """An unrouted human message needs a matching claim."""


class ExpiredReplyThread(PermissionError):
    """An unrouted human response has a conclusively expired root."""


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
            root = store.message_by_ts(channel, parent.thread_ts) if parent.thread_ts else None
            if root and not root.thread_ts and store.lifecycle.all_targets_expired(channel, root.cursor):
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
