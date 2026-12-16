# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
from collections import defaultdict

# Third party imports
from celery import shared_task

# Module imports
from plane.db.models import Notification, ProjectMember, PushSubscription
from plane.utils.exception_logger import log_exception
from plane.utils.web_push import build_payload, is_push_enabled, send_to_subscription


@shared_task
def send_push_notifications(notification_ids):
    if not is_push_enabled():
        return

    notifications = list(
        Notification.objects.filter(pk__in=notification_ids, receiver__is_active=True, read_at__isnull=True)
        .select_related("workspace", "triggered_by")
        .order_by("created_at")
    )
    if not notifications:
        return

    subscriptions = defaultdict(list)
    for subscription in PushSubscription.objects.filter(user_id__in={n.receiver_id for n in notifications}):
        subscriptions[subscription.user_id].append(subscription)
    if not subscriptions:
        return

    # Access may have been revoked between the notification being created and now
    members = set(
        ProjectMember.objects.filter(
            project_id__in={n.project_id for n in notifications},
            member_id__in=subscriptions.keys(),
            is_active=True,
        ).values_list("project_id", "member_id")
    )

    # One push per receiver and work item, however many fields were changed at once
    grouped = defaultdict(list)
    for notification in notifications:
        if (notification.project_id, notification.receiver_id) in members:
            grouped[(notification.receiver_id, notification.entity_identifier)].append(notification)

    for (receiver_id, _), group in grouped.items():
        payload = build_payload(group)
        for subscription in subscriptions.get(receiver_id, []):
            send_to_subscription(subscription, payload)


def queue_push_notifications(notifications):
    """Enqueue push delivery for freshly created notifications. Never raises."""
    if not notifications or not is_push_enabled():
        return
    try:
        send_push_notifications.delay([str(n.id) for n in notifications])
    except Exception as e:
        log_exception(e)
