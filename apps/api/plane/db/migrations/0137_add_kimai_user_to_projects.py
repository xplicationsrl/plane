# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.conf import settings
from django.db import migrations

MEMBER = 15


def forward(apps, schema_editor):
    """Add the Kimai integration user to every existing project, as new projects now do.

    Same rules as ``add_kimai_user_to_project``: only projects of workspaces the user is an active
    member of; joins as a member (a workspace guest stays a guest); an existing membership keeps
    its role and is re-activated if it was deactivated.
    """
    email = getattr(settings, "KIMAI_USER_EMAIL", "")
    if not email:
        return
    User = apps.get_model("db", "User")
    WorkspaceMember = apps.get_model("db", "WorkspaceMember")
    Project = apps.get_model("db", "Project")
    ProjectMember = apps.get_model("db", "ProjectMember")
    ProjectUserProperty = apps.get_model("db", "ProjectUserProperty")

    user = User.objects.filter(email__iexact=email).first()
    if user is None:
        return

    workspace_roles = dict(
        WorkspaceMember.objects.filter(member=user, is_active=True, deleted_at__isnull=True).values_list(
            "workspace_id", "role"
        )
    )
    if not workspace_roles:
        return

    projects = Project.objects.filter(workspace_id__in=workspace_roles.keys(), deleted_at__isnull=True)
    memberships = {
        m.project_id: m
        for m in ProjectMember.objects.filter(member=user, deleted_at__isnull=True, project__in=projects)
    }
    properties = set(
        ProjectUserProperty.objects.filter(user=user, deleted_at__isnull=True, project__in=projects).values_list(
            "project_id", flat=True
        )
    )

    new_members, new_properties, reactivate = [], [], []
    for project in projects:
        membership = memberships.get(project.id)
        if membership is None:
            role = min(workspace_roles[project.workspace_id], MEMBER)
            new_members.append(
                ProjectMember(project=project, workspace_id=project.workspace_id, member=user, role=role)
            )
        elif not membership.is_active:
            reactivate.append(membership.id)
        if project.id not in properties:
            new_properties.append(ProjectUserProperty(project=project, workspace_id=project.workspace_id, user=user))

    ProjectMember.objects.bulk_create(new_members, batch_size=500, ignore_conflicts=True)
    ProjectMember.objects.filter(id__in=reactivate).update(is_active=True)
    ProjectUserProperty.objects.bulk_create(new_properties, batch_size=500, ignore_conflicts=True)


class Migration(migrations.Migration):
    dependencies = [
        ("db", "0136_intake_form_source_forms"),
    ]

    operations = [
        migrations.RunPython(forward, migrations.RunPython.noop),
    ]
