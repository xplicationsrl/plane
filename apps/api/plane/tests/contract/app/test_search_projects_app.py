# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Contract tests for project results in global search (the top search bar).

Global search finds projects from every workspace the user belongs to, with
the same rules as that workspace's projects list: workspace admins
find every project, members also find public projects they have not joined,
guests only find projects they belong to. Archived projects never show.
"""

from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import Project, ProjectMember, User, Workspace, WorkspaceMember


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


@pytest.fixture
def other_workspace(db):
    owner = User.objects.create(email=f"owner-{uuid4().hex[:8]}@plane.so", username=f"owner_{uuid4().hex[:8]}")
    return Workspace.objects.create(name="Other Workspace", owner=owner, slug=f"other-{uuid4().hex[:8]}")


@pytest.fixture
def other_projects(other_workspace):
    return {
        "public": _project(other_workspace, "Findme other public", "OP"),
        "private": _project(other_workspace, "Findme other private", "OS", network=0),
    }


@pytest.mark.contract
@pytest.mark.django_db
class TestGlobalSearchProjectsAcrossWorkspaces:
    def test_finds_projects_in_other_workspaces_by_role(
        self, session_client, create_user, workspace, projects, other_workspace, other_projects
    ):
        WorkspaceMember.objects.create(workspace=other_workspace, member=create_user, role=15)

        rows = session_client.get(
            f"/api/workspaces/{workspace.slug}/search/", {"entities": "project", "search": "findme"}
        ).data["results"]["project"]

        # admin here: every project; member there: public ones only
        assert {row["identifier"] for row in rows} == {"FJ", "FP", "FS", "OP"}
        # current workspace first, and each row says which workspace it is in
        assert [row["workspace__slug"] for row in rows][:3] == [workspace.slug] * 3
        other = next(row for row in rows if row["identifier"] == "OP")
        assert (other["workspace__slug"], other["workspace__name"]) == (other_workspace.slug, "Other Workspace")

    def test_admin_of_other_workspace_finds_its_private_projects(
        self, session_client, create_user, workspace, projects, other_workspace, other_projects
    ):
        WorkspaceMember.objects.create(workspace=other_workspace, member=create_user, role=20)
        assert {"OP", "OS"} <= _found(session_client, workspace)

    def test_skips_workspaces_the_user_is_not_in(self, session_client, workspace, projects, other_projects):
        assert _found(session_client, workspace) == {"FJ", "FP", "FS"}

    def test_skips_workspaces_the_user_left(
        self, session_client, create_user, workspace, projects, other_workspace, other_projects
    ):
        WorkspaceMember.objects.create(workspace=other_workspace, member=create_user, role=20, is_active=False)
        assert _found(session_client, workspace) == {"FJ", "FP", "FS"}
