import re

from django.utils import timezone
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from apps.people.serializers import PersonSerializer
from apps.people.services import normalize_mobile_e164

from .models import Permission, Role, RolePermission, Scope


class LoginSerializer(TokenObtainPairSerializer):
    """POST /auth/login — {login_id, password} -> access + refresh.

    TokenObtainPairSerializer already keys the username field off
    User.USERNAME_FIELD dynamically, so "login_id" just works. The only
    addition here is stamping last_login_at (docs/01-data-model.md), which
    simplejwt's own UPDATE_LAST_LOGIN only ever does for the built-in
    AbstractBaseUser.last_login field, not this one.
    """

    def validate(self, attrs):
        data = super().validate(attrs)
        assert self.user is not None  # set by super().validate() on success
        self.user.last_login_at = timezone.now()
        self.user.save(update_fields=["last_login_at"])
        return data


class _OTPMobileField(serializers.CharField):
    """Accepts any form normalize_mobile_e164 understands (10 digits,
    0-/91-/+91-prefixed, spaces/dashes) and returns E.164. Anything else is
    a 400 here — previously the ValueError escaped the view as a 500."""

    default_error_messages = {"invalid": "Enter a valid 10-digit mobile number."}

    def to_internal_value(self, data):
        raw = super().to_internal_value(data)
        try:
            mobile = normalize_mobile_e164(raw)
        except ValueError:
            self.fail("invalid")
        if not re.fullmatch(r"\+\d{10,15}", mobile):
            self.fail("invalid")
        return mobile


class OTPRequestSerializer(serializers.Serializer):
    mobile = _OTPMobileField()


class OTPVerifySerializer(serializers.Serializer):
    mobile = _OTPMobileField()
    otp = serializers.RegexField(r"^\d{6}$")


class RoleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Role
        fields = ["id", "code", "name", "description", "is_system"]


# Response-only shapes (docs/06-conventions.md: "one serializer per read
# shape") for the plain APIViews in views.py, which otherwise have no
# introspectable response schema — needed for `npm run generate:api` to
# produce accurate types for anything the frontend actually renders.


class TokenPairSerializer(serializers.Serializer):
    """POST /auth/login, POST /auth/otp/verify response shape."""

    access = serializers.CharField()
    refresh = serializers.CharField()


class OTPRequestResponseSerializer(serializers.Serializer):
    detail = serializers.CharField()
    expires_in = serializers.IntegerField()


class RoleSummarySerializer(serializers.Serializer):
    code = serializers.CharField()
    name = serializers.CharField()


class PermissionSummarySerializer(serializers.Serializer):
    module = serializers.CharField()
    verb = serializers.CharField()
    scope = serializers.CharField()


class MeSerializer(serializers.Serializer):
    id = serializers.CharField()
    login_id = serializers.CharField()
    person = PersonSerializer(allow_null=True)
    roles = RoleSummarySerializer(many=True)
    permissions = PermissionSummarySerializer(many=True)


# --- Roles & Permissions screen (apps.iam.matrix) --- #


class RolePermissionSerializer(serializers.ModelSerializer):
    """One ticked cell of the grid. `scope` is decided by the server
    (apps.iam.matrix.grant), never sent by the client."""

    role = serializers.PrimaryKeyRelatedField(queryset=Role.objects.all())
    permission = serializers.PrimaryKeyRelatedField(queryset=Permission.objects.all())

    class Meta:
        model = RolePermission
        fields = ["id", "role", "permission", "scope"]
        read_only_fields = ["scope"]


class MatrixRoleSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    code = serializers.CharField()
    name = serializers.CharField()
    description = serializers.CharField()


class MatrixPermissionSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    verb = serializers.CharField()
    verb_label = serializers.CharField()
    code = serializers.CharField()


class MatrixModuleSerializer(serializers.Serializer):
    module = serializers.CharField()
    name = serializers.CharField()
    permissions = MatrixPermissionSerializer(many=True)


class MatrixGrantSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    role = serializers.UUIDField()
    permission = serializers.UUIDField()
    scope = serializers.ChoiceField(choices=Scope.choices)


class MatrixCellSerializer(serializers.Serializer):
    role = serializers.UUIDField()
    permission = serializers.UUIDField()


class PermissionMatrixSerializer(serializers.Serializer):
    """GET /iam/role-permissions/matrix/ response shape."""

    roles = MatrixRoleSerializer(many=True)
    modules = MatrixModuleSerializer(many=True)
    grants = MatrixGrantSerializer(many=True)
    locked = MatrixCellSerializer(many=True)
    can_add = serializers.BooleanField()
    can_edit = serializers.BooleanField()
