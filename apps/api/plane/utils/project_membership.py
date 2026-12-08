# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Open-door project access.

In this deployment a workspace member who can see a project may work in it: opening a public
project makes them a member on the spot, with the same role the "Join" button used to give
(their workspace role). Private projects keep their rule: only workspace admins get in this way.
"""


def ensure_project_membership(user, project):
    """Return the user's active membership of ``project``, creating it when the user may just walk in.

    Returns ``None`` when the user is not an active member of the workspace, or the project is
    private and they are not a workspace admin.
    """
    from plane.db.models import ProjectMember, ProjectNetwork, ProjectUserProperty, WorkspaceMember
    from plane.db.models.project import ROLE

    membership = ProjectMember.objects.filter(project=project, member=user).first()
    if membership is not None and membership.is_active:
        return membership

    workspace_member = (
        WorkspaceMember.objects.filter(workspace_id=project.workspace_id, member=user, is_active=True)
        .only("role")
        .first()
    )
    if workspace_member is None:
        return None
    if project.network == ProjectNetwork.SECRET.value and workspace_member.role != ROLE.ADMIN.value:
        return None

    role = workspace_member.role
    if membership is not None:
        # Removed earlier: back in with the role a fresh joiner gets, not the old one.
        membership.is_active = True
        membership.role = role
        membership.save(update_fields=["is_active", "role", "updated_at"])
        return membership

    # bulk_create skips ProjectMember.save(), which would insert a ProjectUserProperty blindly and
    # fail when one is left over from an earlier membership. ignore_conflicts also covers the two
    # requests of one page load racing to make the row.
    ProjectMember.objects.bulk_create(
        [ProjectMember(project=project, member=user, role=role, workspace_id=project.workspace_id)],
        ignore_conflicts=True,
    )
    ProjectUserProperty.objects.get_or_create(
        project=project, user=user, defaults={"workspace_id": project.workspace_id}
    )
    return ProjectMember.objects.get(project=project, member=user)


def add_kimai_user_to_project(project):
    """Make the Kimai integration user (``settings.KIMAI_USER_EMAIL``) a member of a new project.

    Kimai reads projects and work items through that user's API key, so it has to be in every
    project. It joins as a member (a workspace guest stays a guest). Nothing happens when the
    setting is empty, the user does not exist, or is not an active member of the workspace.
    """
    from django.conf import settings

    from plane.db.models import ProjectMember, ProjectUserProperty, User, WorkspaceMember
    from plane.db.models.project import ROLE

    email = getattr(settings, "KIMAI_USER_EMAIL", "")
    if not email:
        return None
    user = User.objects.filter(email__iexact=email).first()
    if user is None:
        return None
    workspace_role = (
        WorkspaceMember.objects.filter(workspace_id=project.workspace_id, member=user, is_active=True)
        .values_list("role", flat=True)
        .first()
    )
    if workspace_role is None:
        return None

    membership = ProjectMember.objects.filter(project=project, member=user).first()
    if membership is not None:
        # Already in (it created the project, or is its lead): leave the role alone.
        if not membership.is_active:
            membership.is_active = True
            membership.save(update_fields=["is_active", "updated_at"])
        return membership

    role = min(workspace_role, ROLE.MEMBER.value)
    ProjectMember.objects.bulk_create(
        [ProjectMember(project=project, member=user, role=role, workspace_id=project.workspace_id)],
        ignore_conflicts=True,
    )
    ProjectUserProperty.objects.get_or_create(
        project=project, user=user, defaults={"workspace_id": project.workspace_id}
    )
    return ProjectMember.objects.get(project=project, member=user)
