"""The Roles & Permissions screen: reading the live role x permission grid
and granting, rescoping or revoking one cell of it.

docs/03-rbac.md (loaded by seed_roles) is the *default* matrix. Once
seeded, the live grants are RolePermission rows, and a user holding
`iam:add` (tick) / `iam:edit` (untick) can change them here. Every change goes through
the functions below, never a bare save, so the lockout guard always runs.
RolePermission is an AuditedModel, so each change is in the audit trail
without any manual audit call.
"""

from django.db import transaction
from rest_framework.exceptions import APIException, ValidationError

from .models import Permission, Role, RolePermission, Scope, User, Verb

# The module this screen itself is gated on (RolePermissionViewSet.module).
IAM_MODULE = "iam"

# Display names for module slugs, in docs/03-rbac.md's row order — the
# grid is grouped and ordered by this. Presentation only: a module that
# isn't listed still shows up (after these, under its slug), so adding a
# module to the matrix never needs a change here to be editable.
MODULE_LABELS: dict[str, str] = {
    "enquiry": "Enquiry",
    "admission": "Admission",
    "trial": "Trial",
    "idcard": "ID card",
    "students": "Student master profile",
    "student_profile": "Student profile completion",
    "documents": "Documents",
    "batch": "Batch / training",
    "batch_admin": "Batch management",
    "attendance": "Attendance",
    "fees": "Fees / discounts",
    "payment": "Payments & verification",
    "payment_self": "Pay own fees online",
    "performance": "Performance & IDP",
    "coach_evaluation": "Coach evaluation",
    "medical": "Medical & injury (confidential)",
    "competition": "Match / tournament / statistics",
    "athlete": "Athlete profile / rating / media",
    "scouting": "Scouting / opportunity / placement",
    "commercial": "Contracts / commercial / revenue",
    "residential": "Residential",
    "transport": "Transport",
    "equipment": "Equipment",
    "facility": "Facility",
    "communication": "Communication",
    "grievance": "Complaints / incidents / discipline",
    "reporting": "Reports & MIS",
    "iam": "User access & roles",
    "audit": "Audit trail",
}

_VERB_ORDER = [v.value for v in Verb]


# Without these three on at least one role, nobody could open or change
# this screen again — the only cells the grid ever refuses to untick.
_MANAGE_VERBS = (Verb.VIEW, Verb.ADD, Verb.EDIT)


class GrantLocked(APIException):
    status_code = 409
    default_code = "grant_locked"
    default_detail = (
        "This is the last role that can manage roles & permissions. Give this action "
        "to another role first, so someone can still manage them."
    )


def _last_holder_grants(grants: list[RolePermission]) -> list[RolePermission]:
    """The `iam` view/add/edit grants held by exactly one role — removing
    any of them would leave nobody able to manage this screen."""
    by_permission: dict = {}
    for g in grants:
        if g.permission.module == IAM_MODULE and g.permission.verb in _MANAGE_VERBS:
            by_permission.setdefault(g.permission_id, []).append(g)
    return [rows[0] for rows in by_permission.values() if len(rows) == 1]


def _assert_not_last_holder(grant_row: RolePermission) -> None:
    permission = grant_row.permission
    if permission.module != IAM_MODULE or permission.verb not in _MANAGE_VERBS:
        return
    others = (
        RolePermission.objects.select_for_update()
        .filter(permission=permission)
        .exclude(pk=grant_row.pk)
    )
    if not others.exists():
        raise GrantLocked()


def matrix_for(user: User) -> dict:
    """Everything the grid needs in one read: roles (columns), permissions
    grouped by module (rows), the current grants (cells), which cells are
    locked (see _last_holder_grants), and whether this user may edit.
    Anyone with iam add/edit may change every other cell, including their
    own role's."""
    roles = list(Role.objects.order_by("created_at", "code"))
    permissions = list(Permission.objects.all())

    order = {slug: i for i, slug in enumerate(MODULE_LABELS)}
    permissions.sort(
        key=lambda p: (order.get(p.module, len(order)), p.module, _VERB_ORDER.index(p.verb))
    )

    modules: list[dict] = []
    for permission in permissions:
        if not modules or modules[-1]["module"] != permission.module:
            modules.append(
                {
                    "module": permission.module,
                    "name": MODULE_LABELS.get(
                        permission.module, permission.module.replace("_", " ").capitalize()
                    ),
                    "permissions": [],
                }
            )
        modules[-1]["permissions"].append(
            {
                "id": permission.id,
                "verb": permission.verb,
                "verb_label": permission.get_verb_display(),
                "code": f"{permission.module}.{permission.verb}",
            }
        )

    grants = list(RolePermission.objects.select_related("permission"))

    return {
        "roles": [
            {"id": r.id, "code": r.code, "name": r.name, "description": r.description}
            for r in roles
        ],
        "modules": modules,
        "grants": [
            {"id": g.id, "role": g.role_id, "permission": g.permission_id, "scope": g.scope}
            for g in grants
        ],
        "locked": [
            {"role": g.role_id, "permission": g.permission_id} for g in _last_holder_grants(grants)
        ],
        "can_add": user.has_perm_for(IAM_MODULE, Verb.ADD),
        "can_edit": user.has_perm_for(IAM_MODULE, Verb.EDIT),
    }


@transaction.atomic
def grant(user: User, *, role: Role, permission: Permission) -> RolePermission:
    """Tick one cell. The screen is a plain yes/no grid, so the scope is
    worked out here: a role that only sees its own records in this module
    (Student, Parent, a Coach on attendance) gets "own" for the new action
    too; everyone else gets "all". That way ticking "Add" for a Parent
    never lets them reach other families' records."""
    if RolePermission.objects.filter(role=role, permission=permission).exists():
        raise ValidationError(
            {"permission": ["This role already has this permission."]}, code="already_granted"
        )
    own_in_module = RolePermission.objects.filter(
        role=role, permission__module=permission.module, scope=Scope.OWN
    ).exists()
    return RolePermission.objects.create(
        role=role, permission=permission, scope=Scope.OWN if own_in_module else Scope.ALL
    )


@transaction.atomic
def revoke(user: User, grant_row: RolePermission) -> None:
    """Untick one cell."""
    _assert_not_last_holder(grant_row)
    grant_row.delete()
