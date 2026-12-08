# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from importlib import import_module

import pytest
from django.apps import apps
from django.test import override_settings
from rest_framework import status

from plane.db.models import Project, ProjectMember, ProjectUserProperty, User, Workspace, WorkspaceMember

migration = import_module("plane.db.migrations.0137_add_kimai_user_to_projects")

KIMAI_EMAIL = "kimai@example.com"


@pytest.fixture
def kimai_user(db):
    return User.objects.create(email=KIMAI_EMAIL, username="kimai-app", first_name="Kimai")


def create_project(client, workspace, identifier="KIM"):
    response = client.post(
        f"/api/workspaces/{workspace.slug}/projects/",
        {"name": f"Project {identifier}", "identifier": identifier},
        format="json",
    )
    assert response.status_code == status.HTTP_201_CREATED
    return response.data["id"]


@pytest.mark.contract
class TestKimaiUserAddedToNewProjects:
    @pytest.mark.django_db
    @override_settings(KIMAI_USER_EMAIL=KIMAI_EMAIL)
    def test_kimai_user_joins_new_project_as_member(self, session_client, workspace, kimai_user):
        WorkspaceMember.objects.create(workspace=workspace, member=kimai_user, role=20)

        project_id = create_project(session_client, workspace)

        membership = ProjectMember.objects.get(project_id=project_id, member=kimai_user)
        assert membership.is_active
        assert membership.role == 15
        assert ProjectUserProperty.objects.filter(project_id=project_id, user=kimai_user).exists()

    @pytest.mark.django_db
    @override_settings(KIMAI_USER_EMAIL=KIMAI_EMAIL)
    def test_workspace_guest_stays_guest(self, session_client, workspace, kimai_user):
        WorkspaceMember.objects.create(workspace=workspace, member=kimai_user, role=5)

        project_id = create_project(session_client, workspace)

        assert ProjectMember.objects.get(project_id=project_id, member=kimai_user).role == 5

    @pytest.mark.django_db
    @override_settings(KIMAI_USER_EMAIL=KIMAI_EMAIL)
    def test_not_added_when_not_in_workspace(self, session_client, workspace, kimai_user):
        project_id = create_project(session_client, workspace)

        assert not ProjectMember.objects.filter(project_id=project_id, member=kimai_user).exists()

    @pytest.mark.django_db
    @override_settings(KIMAI_USER_EMAIL="")
    def test_not_added_when_setting_empty(self, session_client, workspace, kimai_user):
        WorkspaceMember.objects.create(workspace=workspace, member=kimai_user, role=20)

        project_id = create_project(session_client, workspace)

        assert not ProjectMember.objects.filter(project_id=project_id, member=kimai_user).exists()

    @pytest.mark.django_db
    @override_settings(KIMAI_USER_EMAIL="")
    def test_creator_keeps_admin_role(self, session_client, workspace, create_user):
        with override_settings(KIMAI_USER_EMAIL=create_user.email):
            project_id = create_project(session_client, workspace)

        assert ProjectMember.objects.get(project_id=project_id, member=create_user).role == 20


def make_project(workspace, identifier):
    return Project.objects.create(name=f"Old {identifier}", identifier=identifier, workspace=workspace)


@pytest.mark.unit
class TestAddKimaiUserToExistingProjectsMigration:
    @pytest.fixture(autouse=True)
    def kimai_email(self, settings):
        settings.KIMAI_USER_EMAIL = KIMAI_EMAIL

    @pytest.mark.django_db
    def test_adds_kimai_user_to_every_project_of_its_workspaces(self, workspace, kimai_user, create_user):
        WorkspaceMember.objects.create(workspace=workspace, member=kimai_user, role=20)
        first, second = make_project(workspace, "OA"), make_project(workspace, "OB")
        other_workspace = Workspace.objects.create(name="Other", owner=create_user, slug="other-ws")
        outside = make_project(other_workspace, "OC")

        migration.forward(apps, None)

        for project in (first, second):
            membership = ProjectMember.objects.get(project=project, member=kimai_user)
            assert membership.is_active and membership.role == 15
            assert ProjectUserProperty.objects.filter(project=project, user=kimai_user).exists()
        assert not ProjectMember.objects.filter(project=outside, member=kimai_user).exists()

    @pytest.mark.django_db
    def test_keeps_existing_role_and_reactivates(self, workspace, kimai_user):
        WorkspaceMember.objects.create(workspace=workspace, member=kimai_user, role=20)
        project = make_project(workspace, "OD")
        ProjectMember.objects.create(project=project, workspace=workspace, member=kimai_user, role=20, is_active=False)

        migration.forward(apps, None)
        migration.forward(apps, None)

        memberships = ProjectMember.objects.filter(project=project, member=kimai_user)
        assert memberships.count() == 1
        assert memberships.get().is_active and memberships.get().role == 20
        assert ProjectUserProperty.objects.filter(project=project, user=kimai_user).count() == 1

    @pytest.mark.django_db
    def test_skips_deleted_projects(self, workspace, kimai_user):
        WorkspaceMember.objects.create(workspace=workspace, member=kimai_user, role=15)
        project = make_project(workspace, "OE")
        project_id = project.id
        project.delete()

        migration.forward(apps, None)

        assert not ProjectMember.all_objects.filter(project_id=project_id, member=kimai_user).exists()
