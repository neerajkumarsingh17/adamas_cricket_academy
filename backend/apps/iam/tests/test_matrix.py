"""The Roles & Permissions screen (apps.iam.matrix, RolePermissionViewSet)."""

import datetime

import pytest
from rest_framework.test import APIClient

from apps.iam.models import Permission, Role, RolePermission, User, UserRole

URL = "/api/v1/iam/role-permissions/"


def _client_as(role_code: str) -> tuple[APIClient, User]:
    user = User.objects.create_user(login_id=f"{role_code}-matrix@example.com")
    UserRole.objects.create(
        user=user, role=Role.objects.get(code=role_code), valid_from=datetime.date(2020, 1, 1)
    )
    client = APIClient()
    client.force_authenticate(user)
    return client, user


def _perm(module: str, verb: str) -> Permission:
    return Permission.objects.get(module=module, verb=verb)


@pytest.mark.django_db
@pytest.mark.parametrize("role_code", ["academy_head", "administration", "it_admin"])
def test_the_grid_lists_every_role_module_and_grant(seeded_roles, role_code):
    client, _ = _client_as(role_code)

    response = client.get(f"{URL}matrix/")

    assert response.status_code == 200, response.data
    data = response.data
    assert len(data["roles"]) == Role.objects.count()
    assert len(data["grants"]) == RolePermission.objects.count()
    assert data["modules"][0]["module"] == "enquiry"
    assert data["modules"][0]["name"] == "Enquiry"
    assert data["modules"][0]["permissions"][0]["code"] == "enquiry.view"
    assert data["can_add"] and data["can_edit"]


@pytest.mark.django_db
@pytest.mark.parametrize("role_code", ["coach", "student", "parent", "accounts"])
def test_roles_without_iam_view_cannot_see_the_grid(seeded_roles, role_code):
    client, _ = _client_as(role_code)

    assert client.get(f"{URL}matrix/").status_code == 403


@pytest.mark.django_db
def test_academy_management_can_view_but_not_change(seeded_roles):
    client, _ = _client_as("academy_management")
    coach = Role.objects.get(code="coach")

    data = client.get(f"{URL}matrix/").data
    assert data["can_add"] is False and data["can_edit"] is False

    response = client.post(
        URL, {"role": coach.id, "permission": _perm("fees", "view").id}, format="json"
    )
    assert response.status_code == 403


@pytest.mark.django_db
def test_academy_head_and_administration_hold_every_action_by_default(seeded_roles):
    for code in ("academy_head", "administration"):
        role = Role.objects.get(code=code)
        held = set(RolePermission.objects.filter(role=role).values_list("permission_id", flat=True))
        verbs = {"view", "add", "edit", "approve", "export"}
        missing = Permission.objects.filter(verb__in=verbs).exclude(id__in=held)
        assert not missing.exists(), f"{code} is missing {list(missing)}"
        assert not RolePermission.objects.filter(role=role, scope="own").exists()


@pytest.mark.django_db
def test_ticking_a_cell_gives_the_role_that_action(seeded_roles):
    client, _ = _client_as("it_admin")
    coach = Role.objects.get(code="coach")
    fees_view = _perm("fees", "view")
    _, coach_user = _client_as("coach")

    response = client.post(URL, {"role": coach.id, "permission": fees_view.id}, format="json")

    assert response.status_code == 201, response.data
    assert response.data["scope"] == "all"
    fresh = User.objects.get(pk=coach_user.pk)
    assert fresh.has_perm_for("fees", "view")


@pytest.mark.django_db
def test_ticking_a_cell_for_an_own_records_role_stays_own_records(seeded_roles):
    client, _ = _client_as("it_admin")
    parent = Role.objects.get(code="parent")

    response = client.post(
        URL, {"role": parent.id, "permission": _perm("students", "edit").id}, format="json"
    )

    assert response.status_code == 201, response.data
    assert response.data["scope"] == "own"


@pytest.mark.django_db
def test_ticking_an_already_ticked_cell_is_refused(seeded_roles):
    client, _ = _client_as("it_admin")
    admin = Role.objects.get(code="administration")

    response = client.post(
        URL, {"role": admin.id, "permission": _perm("fees", "view").id}, format="json"
    )

    assert response.status_code == 400


@pytest.mark.django_db
def test_unticking_a_cell_takes_the_action_away(seeded_roles):
    client, _ = _client_as("it_admin")
    row = RolePermission.objects.get(role__code="coach", permission=_perm("batch", "edit"))

    response = client.delete(f"{URL}{row.id}/")

    assert response.status_code == 204
    assert not RolePermission.objects.filter(pk=row.pk).exists()


@pytest.mark.django_db
@pytest.mark.parametrize("role_code", ["academy_head", "administration"])
def test_academy_head_and_administration_can_change_every_cell_even_their_own(
    seeded_roles, role_code
):
    client, _ = _client_as(role_code)
    own_iam_edit = RolePermission.objects.get(role__code=role_code, permission=_perm("iam", "edit"))
    own_medical_view = RolePermission.objects.get(
        role__code=role_code, permission=_perm("medical", "view")
    )

    assert client.get(f"{URL}matrix/").data["locked"] == []
    assert client.delete(f"{URL}{own_medical_view.id}/").status_code == 204
    assert client.delete(f"{URL}{own_iam_edit.id}/").status_code == 204


@pytest.mark.django_db
def test_the_last_role_that_can_manage_permissions_cannot_lose_it(seeded_roles):
    client, _ = _client_as("academy_head")
    iam_edit = _perm("iam", "edit")
    RolePermission.objects.filter(permission=iam_edit).exclude(role__code="academy_head").delete()
    last = RolePermission.objects.get(permission=iam_edit)

    locked = client.get(f"{URL}matrix/").data["locked"]
    response = client.delete(f"{URL}{last.id}/")

    assert [(str(c["role"]), str(c["permission"])) for c in locked] == [
        (str(last.role_id), str(iam_edit.id))
    ]
    assert response.status_code == 409
    assert response.data["code"] == "grant_locked"
    assert RolePermission.objects.filter(pk=last.pk).exists()


@pytest.mark.django_db
def test_there_is_no_plain_list_or_detail(seeded_roles):
    client, _ = _client_as("it_admin")
    row = RolePermission.objects.first()

    assert client.get(URL).status_code == 404
    assert client.get(f"{URL}{row.id}/").status_code == 404


@pytest.mark.django_db
def test_the_grid_query_count_does_not_grow_with_roles_and_grants(seeded_roles):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    client, _ = _client_as("it_admin")
    client.get(f"{URL}matrix/")  # warm-up
    with CaptureQueriesContext(connection) as before:
        client.get(f"{URL}matrix/")

    view = _perm("fees", "view")
    for i in range(5):
        role = Role.objects.create(code=f"extra_{i}", name=f"Extra {i}")
        RolePermission.objects.create(role=role, permission=view)
    with CaptureQueriesContext(connection) as after:
        client.get(f"{URL}matrix/")

    assert len(after) == len(before)
