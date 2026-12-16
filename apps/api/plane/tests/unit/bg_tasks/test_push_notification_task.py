# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import base64
import json
import os
from unittest import mock

import http_ece
import pytest
import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from rest_framework import status

from plane.bgtasks.push_notification_task import queue_push_notifications, send_push_notifications
from plane.db.models import Notification, Project, ProjectMember, PushSubscription, User
from plane.utils.web_push import (
    build_payload,
    hash_endpoint,
    is_allowed_push_endpoint,
    send_to_subscription,
)

ENDPOINT = "https://web.push.apple.com/QGx-test-device"
URL = "/api/users/me/push-subscriptions/"


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def public_bytes(key):
    return key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


@pytest.fixture
def vapid(settings):
    key = ec.generate_private_key(ec.SECP256R1())
    settings.VAPID_PRIVATE_KEY = b64(key.private_numbers().private_value.to_bytes(32, "big"))
    settings.VAPID_PUBLIC_KEY = b64(public_bytes(key))
    settings.VAPID_SUBJECT = "mailto:admin@example.com"
    return settings


def subscribe(user, endpoint=ENDPOINT, p256dh="p256dh", auth="auth"):
    return PushSubscription.objects.create(
        user=user, endpoint=endpoint, endpoint_hash=hash_endpoint(endpoint), p256dh=p256dh, auth=auth
    )


@pytest.mark.unit
class TestEndpointAllowlist:
    @pytest.mark.parametrize(
        "endpoint",
        [
            ENDPOINT,
            "https://fcm.googleapis.com/fcm/send/abc",
            "https://updates.push.services.mozilla.com/wpush/v2/abc",
            "https://db5p.notify.windows.com/w/?token=abc",
            "https://web.push.apple.com:443/abc",
        ],
    )
    def test_allowed(self, endpoint):
        assert is_allowed_push_endpoint(endpoint)

    @pytest.mark.parametrize(
        "endpoint",
        [
            None,
            "",
            "http://web.push.apple.com/abc",
            "https://169.254.169.254/latest",
            "https://localhost/abc",
            "https://evilpush.apple.com.attacker.test/abc",
            "https://fcm.googleapis.com.attacker.test/abc",
            "https://web.push.apple.com@attacker.test/abc",
            "https://attacker.test\\@web.push.apple.com/abc",
            "https://web.push.apple.com:8443/abc",
            "https://web.push.apple.com:notaport/abc",
        ],
    )
    def test_rejected(self, endpoint):
        assert not is_allowed_push_endpoint(endpoint)


@pytest.mark.unit
@pytest.mark.django_db
class TestSubscriptionEndpoints:
    body = {"endpoint": ENDPOINT, "keys": {"p256dh": "a", "auth": "b"}}

    def test_requires_authentication(self, api_client):
        assert api_client.get(URL).status_code in (401, 403)
        assert api_client.post(URL, self.body, format="json").status_code in (401, 403)

    def test_disabled_without_keys(self, session_client, settings):
        settings.VAPID_PUBLIC_KEY = ""
        assert session_client.get(URL).data == {"enabled": False, "public_key": None}
        assert session_client.post(URL, self.body, format="json").status_code == 400

    def test_config_exposes_only_public_key(self, session_client, vapid):
        assert session_client.get(URL).data == {"enabled": True, "public_key": vapid.VAPID_PUBLIC_KEY}

    def test_subscribe_is_idempotent(self, session_client, create_user, vapid):
        for _ in range(2):
            assert session_client.post(URL, self.body, format="json").status_code == status.HTTP_204_NO_CONTENT
        assert PushSubscription.objects.get().user == create_user

    def test_device_moves_to_current_user(self, session_client, create_user, vapid):
        other = User.objects.create(email="other@plane.so", username="other")
        subscribe(other)
        session_client.post(URL, self.body, format="json")
        assert PushSubscription.objects.get().user == create_user

    @pytest.mark.parametrize(
        "body",
        [
            {"endpoint": "https://internal.service/x", "keys": {"p256dh": "a", "auth": "b"}},
            {"endpoint": ENDPOINT},
            {"endpoint": ENDPOINT, "keys": {"p256dh": "a"}},
            {"endpoint": ENDPOINT, "keys": {"p256dh": 1, "auth": "b"}},
        ],
    )
    def test_invalid_input(self, session_client, vapid, body):
        assert session_client.post(URL, body, format="json").status_code == 400
        assert not PushSubscription.objects.exists()

    def test_unsubscribe_hard_deletes(self, session_client, create_user):
        subscribe(create_user)
        assert session_client.delete(URL, {"endpoint": ENDPOINT}, format="json").status_code == 204
        assert not PushSubscription.all_objects.exists()

    def test_cannot_unsubscribe_someone_else(self, session_client):
        subscribe(User.objects.create(email="other@plane.so", username="other"))
        session_client.delete(URL, {"endpoint": ENDPOINT}, format="json")
        assert PushSubscription.objects.exists()

    def test_cannot_test_someone_elses_device(self, session_client, vapid):
        subscribe(User.objects.create(email="other@plane.so", username="other"))
        response = session_client.post(f"{URL}test/", {"endpoint": ENDPOINT}, format="json")
        assert response.status_code == 404

    @pytest.mark.parametrize("delivered,expected", [(True, 204), (False, 502)])
    def test_test_push(self, session_client, create_user, vapid, delivered, expected):
        subscribe(create_user)
        with mock.patch("plane.app.views.notification.push.send_to_subscription", return_value=delivered):
            response = session_client.post(f"{URL}test/", {"endpoint": ENDPOINT}, format="json")
        assert response.status_code == expected


@pytest.mark.unit
@pytest.mark.django_db
class TestDelivery:
    def _respond(self, status_code):
        response = requests.Response()
        response.status_code = status_code
        response._content = b""
        return response

    def test_payload_is_encrypted_for_the_device(self, create_user, vapid):
        device_key = ec.generate_private_key(ec.SECP256R1())
        auth_secret = os.urandom(16)
        subscription = subscribe(create_user, p256dh=b64(public_bytes(device_key)), auth=b64(auth_secret))
        payload = {"title": "PL-1 Secret roadmap", "body": "hello"}

        with mock.patch("requests.Session.post", return_value=self._respond(201)) as post:
            assert send_to_subscription(subscription, payload)

        kwargs = post.call_args.kwargs
        assert kwargs["allow_redirects"] is False
        headers = {key.lower(): value for key, value in kwargs["headers"].items()}
        assert headers["authorization"].startswith("vapid ")
        assert b"roadmap" not in kwargs["data"]
        decrypted = http_ece.decrypt(kwargs["data"], private_key=device_key, auth_secret=auth_secret)
        assert json.loads(decrypted) == payload

    @pytest.mark.parametrize("status_code,kept", [(404, False), (410, False), (429, True), (500, True)])
    def test_only_dead_subscriptions_are_removed(self, create_user, vapid, status_code, kept):
        device_key = ec.generate_private_key(ec.SECP256R1())
        subscription = subscribe(create_user, p256dh=b64(public_bytes(device_key)), auth=b64(os.urandom(16)))
        with mock.patch("requests.Session.post", return_value=self._respond(status_code)):
            assert not send_to_subscription(subscription, {})
        assert PushSubscription.all_objects.exists() is kept

    def test_malformed_keys_do_not_raise(self, create_user, vapid):
        assert not send_to_subscription(subscribe(create_user), {})


@pytest.mark.unit
@pytest.mark.django_db
class TestPushTask:
    @pytest.fixture
    def notify(self, workspace, create_user):
        project = Project.objects.create(name="Plane", identifier="PL", workspace=workspace)
        ProjectMember.objects.create(project=project, member=create_user, role=20)
        actor = User.objects.create(email="actor@plane.so", username="actor", display_name="Ana")
        issue_id = "6f1c1a3e-8d61-4a43-9a0e-0d9d9a5b7f10"

        def _notify(field="state", new_value="Done", sender="in_app:issue_activities:subscribed", comment=""):
            return Notification.objects.create(
                workspace=workspace,
                project=project,
                receiver=create_user,
                triggered_by=actor,
                sender=sender,
                entity_name="issue",
                entity_identifier=issue_id,
                data={
                    "issue": {"identifier": "PL", "sequence_id": 7, "name": "Fix login"},
                    "issue_activity": {"field": field, "new_value": new_value, "issue_comment": comment},
                },
            )

        return _notify

    @pytest.mark.parametrize(
        "kwargs,body",
        [
            ({}, "Ana changed the state to Done"),
            ({"field": "comment", "comment": "looks good"}, "Ana: looks good"),
            ({"field": "target_date"}, "Ana updated target date"),
            ({"sender": "in_app:issue_activities:mentioned"}, "Ana mentioned you"),
        ],
    )
    def test_payload(self, notify, workspace, kwargs, body):
        payload = build_payload([notify(**kwargs)])
        assert payload["title"] == "PL-7 Fix login"
        assert payload["body"] == body
        assert payload["url"] == f"/{workspace.slug}/browse/PL-7/"

    def test_one_push_per_work_item_preferring_mentions(self, notify, create_user, vapid):
        subscribe(create_user)
        ids = [notify().id, notify(sender="in_app:issue_activities:mentioned").id]
        with mock.patch("plane.bgtasks.push_notification_task.send_to_subscription") as send:
            send_push_notifications(ids)
        send.assert_called_once()
        assert send.call_args.args[1]["body"] == "Ana mentioned you (+1)"

    def test_every_device_receives_it(self, notify, create_user, vapid):
        subscribe(create_user)
        subscribe(create_user, endpoint=f"{ENDPOINT}-mac")
        with mock.patch("plane.bgtasks.push_notification_task.send_to_subscription") as send:
            send_push_notifications([notify().id])
        assert send.call_count == 2

    def test_skips_revoked_member(self, notify, create_user, vapid):
        subscribe(create_user)
        notification = notify()
        ProjectMember.objects.filter(member=create_user).update(is_active=False)
        with mock.patch("plane.bgtasks.push_notification_task.send_to_subscription") as send:
            send_push_notifications([notification.id])
        send.assert_not_called()

    def test_skips_deactivated_user(self, notify, create_user, vapid):
        subscribe(create_user)
        notification = notify()
        User.objects.filter(pk=create_user.pk).update(is_active=False)
        with mock.patch("plane.bgtasks.push_notification_task.send_to_subscription") as send:
            send_push_notifications([notification.id])
        send.assert_not_called()

    def test_queue_is_noop_when_disabled(self, notify, settings):
        settings.VAPID_PRIVATE_KEY = ""
        with mock.patch.object(send_push_notifications, "delay") as delay:
            queue_push_notifications([notify()])
        delay.assert_not_called()

    def test_queue_never_raises(self, notify, vapid):
        with mock.patch.object(send_push_notifications, "delay", side_effect=ConnectionError):
            queue_push_notifications([notify()])
