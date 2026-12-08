# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""``include_all=true`` on the external work item list returns every work item that is not deleted:
archived, intake (triage) and draft ones and those of an archived project too. Integrations such as
the Kimai time tracker copy all tasks, whatever their state."""

import pytest
from django.utils import timezone
from rest_framework import status

from plane.db.models import Issue, Project, ProjectMember, State


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(name="All Items", identifier="ALL", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20, is_active=True)
    return project


@pytest.fixture
def items(db, workspace, project):
    todo = State.objects.create(name="Todo", project=project, workspace=workspace, group="backlog", default=True)
    triage = State.objects.create(name="Triage", project=project, workspace=workspace, group="triage")

    def make(name, state=todo, **fields):
        issue = Issue(name=name, workspace=workspace, project=project, state=state, **fields)
        issue.save()
        return issue

    created = {
        "open": make("Open"),
        "archived": make("Archived", archived_at=timezone.now()),
        "triage": make("Triage", state=triage),
        "draft": make("Draft", is_draft=True),
    }
    make("Deleted").delete()
    return created


def list_names(client, workspace, project, query=""):
    response = client.get(f"/api/v1/workspaces/{workspace.slug}/projects/{project.id}/work-items/{query}")
    assert response.status_code == status.HTTP_200_OK
    return sorted(item["name"] for item in response.data["results"]), response.data["total_count"]


@pytest.mark.contract
class TestWorkItemListIncludeAll:
    @pytest.mark.django_db
    def test_default_lists_only_active_work_items(self, api_key_client, workspace, project, items):
        assert list_names(api_key_client, workspace, project) == (["Open"], 1)

    @pytest.mark.django_db
    def test_include_all_lists_every_work_item_that_is_not_deleted(self, api_key_client, workspace, project, items):
        expected = ["Archived", "Draft", "Open", "Triage"]
        assert list_names(api_key_client, workspace, project, "?include_all=true") == (expected, 4)

    @pytest.mark.django_db
    def test_include_all_lists_work_items_of_an_archived_project(self, api_key_client, workspace, project, items):
        project.archived_at = timezone.now()
        project.save()

        names, _ = list_names(api_key_client, workspace, project, "?include_all=true")

        assert names == ["Archived", "Draft", "Open", "Triage"]
