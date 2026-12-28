from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import AuthenticationFailed, NotFound
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView

from apps.core.views import ModuleScopedViewSet
from apps.people.serializers import PersonSerializer
from apps.people.services import normalize_mobile_e164

from . import matrix
from .models import Role, RolePermission, User
from .serializers import (
    LoginSerializer,
    MeSerializer,
    OTPRequestResponseSerializer,
    OTPRequestSerializer,
    OTPVerifySerializer,
    PermissionMatrixSerializer,
    RolePermissionSerializer,
    RoleSerializer,
    TokenPairSerializer,
)
from .services import otp_ttl_seconds, request_otp, verify_otp


class LoginView(TokenObtainPairView):
    serializer_class = LoginSerializer

    @extend_schema(responses=TokenPairSerializer)
    def post(self, request, *args, **kwargs):
        return super().post(request, *args, **kwargs)


class OTPRequestView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(request=OTPRequestSerializer, responses=OTPRequestResponseSerializer)
    def post(self, request):
        serializer = OTPRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        mobile = normalize_mobile_e164(serializer.validated_data["mobile"])

        # A number with no login can never verify, so no (paid) SMS is sent
        # to it — but the response is identical, so this doesn't reveal
        # which numbers have accounts. Rate-limited the same either way.
        request_otp(mobile, send=OTPVerifyView._find_user_by_mobile(mobile) is not None)

        return Response({"detail": "OTP sent.", "expires_in": otp_ttl_seconds()})


class OTPVerifyView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(request=OTPVerifySerializer, responses=TokenPairSerializer)
    def post(self, request):
        serializer = OTPVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        mobile = normalize_mobile_e164(serializer.validated_data["mobile"])
        otp = serializer.validated_data["otp"]

        # User first: an unknown number fails without a provider round trip.
        # Same message as an invalid code — don't confirm whether an
        # account exists for this number.
        user = self._find_user_by_mobile(mobile)
        if user is None or not verify_otp(mobile, otp):
            raise AuthenticationFailed("Invalid or expired OTP.")

        user.last_login_at = timezone.now()
        user.save(update_fields=["last_login_at"])

        refresh = RefreshToken.for_user(user)
        return Response({"access": str(refresh.access_token), "refresh": str(refresh)})

    @staticmethod
    def _find_user_by_mobile(mobile: str) -> User | None:
        candidates = list(User.objects.filter(person__mobile=mobile, is_active=True))
        if len(candidates) != 1:
            return None
        return candidates[0]


class RoleViewSet(ModuleScopedViewSet):
    """GET /iam/roles — docs/02-api-spec.md. Read-only: roles are seed data
    (seed_roles), never created/edited through the API.
    """

    module = "iam"
    serializer_class = RoleSerializer
    queryset = Role.objects.all()
    http_method_names = ["get", "head", "options"]


class RolePermissionViewSet(ModuleScopedViewSet):
    """The Roles & Permissions screen (apps.iam.matrix).

    GET    /iam/role-permissions/matrix/  the whole grid   iam:view
    POST   /iam/role-permissions/         tick a cell      iam:add
    DELETE /iam/role-permissions/{id}/    untick a cell    iam:edit

    No plain list/retrieve: the grid is read whole through `matrix`.
    """

    module = "iam"
    serializer_class = RolePermissionSerializer
    queryset = RolePermission.objects.select_related("role", "permission")
    http_method_names = ["get", "post", "delete", "head", "options"]

    @extend_schema(exclude=True)
    def list(self, request, *args, **kwargs):
        raise NotFound()

    @extend_schema(exclude=True)
    def retrieve(self, request, *args, **kwargs):
        raise NotFound()

    @extend_schema(responses=PermissionMatrixSerializer)
    @action(detail=False, methods=["get"], verb="view")
    def matrix(self, request):
        return Response(PermissionMatrixSerializer(matrix.matrix_for(request.user)).data)

    @extend_schema(request=RolePermissionSerializer, responses={201: RolePermissionSerializer})
    def create(self, request, *args, **kwargs):
        serializer = RolePermissionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        row = matrix.grant(request.user, **serializer.validated_data)
        return Response(RolePermissionSerializer(row).data, status=status.HTTP_201_CREATED)

    def destroy(self, request, *args, **kwargs):
        matrix.revoke(request.user, self.get_object())
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses=MeSerializer)
    def get(self, request):
        user = request.user
        return Response(
            {
                "id": str(user.id),
                "login_id": user.login_id,
                "person": PersonSerializer(user.person).data if user.person else None,
                "roles": [{"code": role.code, "name": role.name} for role in user.current_roles()],
                "permissions": [
                    {"module": module, "verb": verb, "scope": scope}
                    for (module, verb), scope in user.resolved_permissions().items()
                ],
            }
        )
