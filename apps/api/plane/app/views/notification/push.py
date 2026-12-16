# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Django imports
from django.conf import settings

# Third party imports
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.db.models import PushSubscription
from plane.utils.web_push import (
    hash_endpoint,
    is_allowed_push_endpoint,
    is_push_enabled,
    send_to_subscription,
)

from ..base import BaseAPIView

MAX_SUBSCRIPTIONS_PER_USER = 20


class PushSubscriptionEndpoint(BaseAPIView):
    def get(self, request):
        enabled = is_push_enabled()
        return Response(
            {"enabled": enabled, "public_key": settings.VAPID_PUBLIC_KEY if enabled else None},
            status=status.HTTP_200_OK,
        )

    def post(self, request):
        if not is_push_enabled():
            return Response({"error": "Push notifications are not configured"}, status=status.HTTP_400_BAD_REQUEST)

        endpoint = request.data.get("endpoint")
        keys = request.data.get("keys")
        if not is_allowed_push_endpoint(endpoint):
            return Response({"error": "Invalid push endpoint"}, status=status.HTTP_400_BAD_REQUEST)
        if not isinstance(keys, dict) or not all(
            isinstance(keys.get(key), str) and 0 < len(keys.get(key)) <= 255 for key in ("p256dh", "auth")
        ):
            return Response({"error": "Invalid subscription keys"}, status=status.HTTP_400_BAD_REQUEST)

        # A browser has one subscription per origin, so an existing row moves to the current user
        PushSubscription.all_objects.update_or_create(
            endpoint_hash=hash_endpoint(endpoint),
            defaults={
                "user": request.user,
                "endpoint": endpoint,
                "p256dh": keys["p256dh"],
                "auth": keys["auth"],
                "deleted_at": None,
            },
        )

        stale = list(
            PushSubscription.objects.filter(user=request.user)
            .order_by("-updated_at")
            .values_list("pk", flat=True)[MAX_SUBSCRIPTIONS_PER_USER:]
        )
        if stale:
            PushSubscription.all_objects.filter(pk__in=stale).delete()

        return Response(status=status.HTTP_204_NO_CONTENT)

    def delete(self, request):
        endpoint = request.data.get("endpoint")
        if not isinstance(endpoint, str):
            return Response({"error": "Invalid push endpoint"}, status=status.HTTP_400_BAD_REQUEST)
        PushSubscription.all_objects.filter(user=request.user, endpoint_hash=hash_endpoint(endpoint)).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class PushSubscriptionTestEndpoint(BaseAPIView):
    def post(self, request):
        endpoint = request.data.get("endpoint")
        subscription = (
            PushSubscription.objects.filter(user=request.user, endpoint_hash=hash_endpoint(endpoint)).first()
            if is_push_enabled() and isinstance(endpoint, str)
            else None
        )
        if subscription is None:
            return Response({"error": "Subscription not found"}, status=status.HTTP_404_NOT_FOUND)

        delivered = send_to_subscription(
            subscription,
            {"title": "Xplication", "body": "Push notifications are working", "url": "/", "tag": "plane-push-test"},
        )
        if not delivered:
            return Response({"error": "The push service rejected the message"}, status=status.HTTP_502_BAD_GATEWAY)
        return Response(status=status.HTTP_204_NO_CONTENT)
