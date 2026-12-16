# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Web Push helpers: configuration, endpoint validation, payloads and delivery."""

# Python imports
import hashlib
import json
import logging
from urllib.parse import urlsplit

# Django imports
from django.conf import settings

# Third party imports
import requests
from pywebpush import WebPushException, webpush

# Module imports
from plane.db.models import PushSubscription

logger = logging.getLogger("plane.worker")

# Subscription endpoints are client supplied URLs that the server later POSTs to.
# Only the browser vendors' push services are accepted, which closes off SSRF.
ALLOWED_PUSH_HOSTS = ("fcm.googleapis.com",)
ALLOWED_PUSH_HOST_SUFFIXES = (
    ".push.apple.com",
    ".push.services.mozilla.com",
    ".notify.windows.com",
)

PUSH_TTL_SECONDS = 24 * 60 * 60
PUSH_TIMEOUT_SECONDS = 10


def is_push_enabled():
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY and settings.VAPID_SUBJECT)


def is_allowed_push_endpoint(endpoint):
    if not isinstance(endpoint, str) or len(endpoint) > 2048:
        return False
    # Backslashes and whitespace are parsed differently by urllib and requests
    if "\\" in endpoint or any(char.isspace() for char in endpoint):
        return False
    try:
        parts = urlsplit(endpoint)
        port = parts.port
    except ValueError:
        return False
    if parts.scheme != "https" or parts.username or parts.password or port not in (None, 443):
        return False
    host = parts.hostname or ""
    return host in ALLOWED_PUSH_HOSTS or host.endswith(ALLOWED_PUSH_HOST_SUFFIXES)


def hash_endpoint(endpoint):
    return hashlib.sha256(endpoint.encode("utf-8")).hexdigest()


class _NoRedirectSession(requests.Session):
    def post(self, url, **kwargs):
        kwargs["allow_redirects"] = False
        return super().post(url, **kwargs)


def _truncate(value, length):
    value = " ".join(str(value or "").split())
    return value if len(value) <= length else value[: length - 1] + "…"


def build_payload(notifications):
    """Build a single push payload for notifications about one work item and one receiver."""
    notification = next((n for n in notifications if "mentioned" in n.sender), notifications[0])
    data = notification.data or {}
    issue = data.get("issue") or {}
    activity = data.get("issue_activity") or {}

    actor = notification.triggered_by.display_name if notification.triggered_by else "Someone"
    field = activity.get("field")
    new_value = activity.get("new_value")
    comment = activity.get("issue_comment")

    if "mentioned" in notification.sender:
        body = f"{actor} mentioned you"
    elif field == "comment" and comment:
        body = f"{actor}: {comment}"
    elif field == "state" and new_value not in (None, "None", ""):
        body = f"{actor} changed the state to {new_value}"
    elif field and field != "None":
        body = f"{actor} updated {field.replace('_', ' ')}"
    else:
        body = f"{actor} updated this work item"

    body = _truncate(body, 240)
    if len(notifications) > 1:
        body += f" (+{len(notifications) - 1})"

    reference = f"{issue.get('identifier')}-{issue.get('sequence_id')}"
    return {
        "title": _truncate(f"{reference} {issue.get('name', '')}", 120),
        "body": body,
        "url": f"/{notification.workspace.slug}/browse/{reference}/",
        "tag": str(notification.entity_identifier),
    }


def send_to_subscription(subscription, payload):
    """Deliver a payload to one device. Returns True if the push service accepted it."""
    if not is_allowed_push_endpoint(subscription.endpoint):
        return False
    try:
        with _NoRedirectSession() as session:
            response = webpush(
                subscription_info={
                    "endpoint": subscription.endpoint,
                    "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth},
                },
                data=json.dumps(payload),
                vapid_private_key=settings.VAPID_PRIVATE_KEY,
                # pywebpush mutates the claims (aud, exp), so pass a fresh dict every time
                vapid_claims={"sub": settings.VAPID_SUBJECT},
                ttl=PUSH_TTL_SECONDS,
                timeout=PUSH_TIMEOUT_SECONDS,
                headers={"Urgency": "high"},
                requests_session=session,
            )
        return 200 <= response.status_code < 300
    except WebPushException as e:
        status_code = getattr(e.response, "status_code", None)
        if status_code in (404, 410):
            # The browser dropped this subscription; it will never work again
            PushSubscription.all_objects.filter(pk=subscription.pk).delete()
        else:
            logger.warning("Web push delivery failed", extra={"status_code": status_code})
        return False
    except Exception as e:
        # One broken device must not stop delivery to the others
        logger.warning("Web push delivery failed", extra={"error": type(e).__name__})
        return False
