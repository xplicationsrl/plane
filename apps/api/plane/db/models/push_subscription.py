# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Django imports
from django.conf import settings
from django.db import models

# Module imports
from .base import BaseModel


class PushSubscription(BaseModel):
    """A browser/device registered to receive Web Push notifications for a user.

    Rows are always hard deleted: `endpoint_hash` is unique, and a soft deleted
    row would block the same device from subscribing again.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="push_subscriptions",
    )
    endpoint = models.TextField()
    # sha256 of the endpoint, used for lookups and uniqueness
    endpoint_hash = models.CharField(max_length=64, unique=True)
    p256dh = models.CharField(max_length=255)
    auth = models.CharField(max_length=255)

    class Meta:
        verbose_name = "Push Subscription"
        verbose_name_plural = "Push Subscriptions"
        db_table = "push_subscriptions"
        ordering = ("-created_at",)

    def __str__(self):
        return f"<{self.user_id}>"
