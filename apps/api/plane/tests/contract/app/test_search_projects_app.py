# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Contract tests for project results in global search (the top search bar).

Global search finds the same projects as the projects list: workspace admins
find every project, members also find public projects they have not joined,
guests only find projects they belong to. Archived projects never show.
"""

from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import Project, ProjectMember, User, WorkspaceMember


def _project(workspace, name, identifier, network=2, **extra):
    return Project.objects.create(name=name, identifier=identifier, workspace=workspace, network=network, **extra)


@pytest.fixture
def projects(db, workspace, create_user):
    """Projects the owner (create_user) is not a member of, plus one they joined."""
    joined = _project(workspace, "Findme joined", "FJ")
    ProjectMember.objects.create(project=joined, member=create_user, workspace=workspace, role=20)
    return {
        "joined": joined,
        "public": _project(workspace, "Findme public", "FP"),
        "private": _project(workspace, "Findme private", "FS", network=0),
        "archived": _project(workspace, "Findme archived", "FA", archived_at=timezone.now()),
    }


def _client_for(workspace, role, projects=()):
    unique_id = uuid4().hex[:8]
    user = User.objects.create(email=f"user-{unique_id}@plane.so", username=f"user_{unique_id}")
    if role is not None:
        WorkspaceMember.objects.create(workspace=workspace, member=user, role=role)
    for project in projects:
        ProjectMember.objects.create(project=project, member=user, workspace=workspace, role=role)
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _found(client, workspace, search="findme", **params):
    response = client.get(
        f"/api/workspaces/{workspace.slug}/search/",
        {"entities": "project", "search": search, **params},
    )
    assert response.status_code == status.HTTP_200_OK, response.data
    return {row["identifier"] for row in response.data["results"]["project"]}


@pytest.mark.contract
@pytest.mark.django_db
class TestGlobalSearchProjects:
    def test_admin_finds_every_unarchived_project(self, session_client, workspace, projects):
        assert _found(session_client, workspace) == {"FJ", "FP", "FS"}

    def test_admin_finds_projects_from_inside_a_project(self, session_client, workspace, projects):
        found = _found(session_client, workspace, project_id=str(projects["joined"].id), workspace_search="false")
        assert found == {"FJ", "FP", "FS"}

    def test_matches_identifier(self, session_client, workspace, projects):
        assert _found(session_client, workspace, search="fs") == {"FS"}

    def test_member_finds_joined_and_public_projects(self, workspace, projects):
        client = _client_for(workspace, 15, projects=[projects["joined"]])
        assert _found(client, workspace) == {"FJ", "FP"}

    def test_member_finds_private_project_they_joined(self, workspace, projects):
        client = _client_for(workspace, 15, projects=[projects["private"]])
        assert _found(client, workspace) == {"FJ", "FP", "FS"}

    def test_guest_only_finds_joined_projects(self, workspace, projects):
        client = _client_for(workspace, 5, projects=[projects["joined"]])
        assert _found(client, workspace) == {"FJ"}

    def test_outsider_finds_nothing(self, workspace, projects):
        client = _client_for(workspace, None)
        assert _found(client, workspace) == set()
