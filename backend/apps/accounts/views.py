from datetime import datetime, timezone

from django.contrib.auth.hashers import check_password, make_password
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import Role, StaffDuty, User, normalize_staff_duty
from apps.accounts.validators import restaurant_username_taken
from apps.tenants.logging import log_action
from apps.tenants.viewsets import get_request_tenant


class UserSerializer(serializers.ModelSerializer):
    tenant_name = serializers.CharField(source="tenant.name", read_only=True, allow_null=True)
    tenant_slug = serializers.CharField(source="tenant.slug", read_only=True, allow_null=True)

    class Meta:
        model = User
        fields = (
            "id", "name", "username", "email", "role", "duty", "is_active",
            "last_login_at", "tenant", "tenant_name", "tenant_slug",
        )
        read_only_fields = ("id", "last_login_at", "tenant", "tenant_name", "tenant_slug")

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["duty"] = normalize_staff_duty(data.get("duty"))
        return data


class StaffCreateSerializer(serializers.ModelSerializer):
    pin = serializers.CharField(write_only=True, min_length=4, max_length=4)

    class Meta:
        model = User
        fields = ("id", "name", "username", "pin", "is_active", "role", "duty")
        read_only_fields = ("id",)

    def validate_username(self, value):
        if restaurant_username_taken(value):
            raise serializers.ValidationError(
                "This username is already used by another restaurant account."
            )
        return value

    def validate_duty(self, value):
        return normalize_staff_duty(value)

    def create(self, validated_data):
        pin = validated_data.pop("pin")
        validated_data["pin_hash"] = make_password(pin)
        validated_data["role"] = Role.STAFF
        validated_data["duty"] = normalize_staff_duty(
            validated_data.get("duty") or StaffDuty.FLOOR
        )
        validated_data["tenant"] = get_request_tenant(self.context["request"])
        return super().create(validated_data)


def _issue_tokens(user: User):
    refresh = RefreshToken.for_user(user)
    refresh["tenant_id"] = str(user.tenant_id) if user.tenant_id else None
    refresh["role"] = user.role
    refresh["duty"] = normalize_staff_duty(getattr(user, "duty", None))
    refresh["tv"] = int(getattr(user, "token_version", 0) or 0)
    access = refresh.access_token
    access["tv"] = int(getattr(user, "token_version", 0) or 0)
    return {
        "access": str(access),
        "refresh": str(refresh),
        "user": UserSerializer(user).data,
    }


class AdminLoginView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        username = request.data.get("username", "").strip()
        password = request.data.get("password", "")
        tenant_slug = request.data.get("tenant_slug", "").strip()

        qs = User.objects.filter(username=username, role=Role.ADMIN, is_active=True).select_related("tenant")
        if tenant_slug:
            qs = qs.filter(tenant__slug=tenant_slug)
        try:
            user = qs.get()
        except User.DoesNotExist:
            log_action(
                action="auth.admin_login_failed",
                message=f"Failed admin login for username '{username}'",
                request=request,
            )
            return Response({"detail": "Invalid credentials"}, status=status.HTTP_401_UNAUTHORIZED)
        if user.tenant_id and not user.tenant.is_active:
            return Response({"detail": "Restaurant suspended"}, status=status.HTTP_403_FORBIDDEN)
        if not user.check_password(password):
            log_action(
                tenant=user.tenant,
                action="auth.admin_login_failed",
                message=f"Failed admin login for '{username}' (wrong password)",
                request=request,
            )
            return Response({"detail": "Invalid credentials"}, status=status.HTTP_401_UNAUTHORIZED)
        user.last_login_at = datetime.now(timezone.utc)
        user.save(update_fields=["last_login_at"])

        log_action(
            tenant=user.tenant,
            user=user,
            action="auth.admin_login",
            message=f"Admin '{user.username}' logged in",
            request=request,
        )
        return Response(_issue_tokens(user))


class SuperAdminLoginView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        username = request.data.get("username", "").strip()
        password = request.data.get("password", "")

        try:
            user = User.objects.get(username=username, role=Role.SUPERADMIN, is_active=True)
        except User.DoesNotExist:
            log_action(
                action="auth.superadmin_login_failed",
                message=f"Failed superadmin login for username '{username}'",
                request=request,
            )
            return Response({"detail": "Invalid credentials"}, status=status.HTTP_401_UNAUTHORIZED)
        if not user.check_password(password):
            log_action(
                user=user,
                action="auth.superadmin_login_failed",
                message=f"Failed superadmin login for '{username}' (wrong password)",
                request=request,
            )
            return Response({"detail": "Invalid credentials"}, status=status.HTTP_401_UNAUTHORIZED)

        user.last_login_at = datetime.now(timezone.utc)
        user.save(update_fields=["last_login_at"])

        log_action(
            user=user,
            action="auth.superadmin_login",
            message=f"Superadmin '{user.username}' logged in",
            request=request,
        )
        return Response(_issue_tokens(user))


class StaffLoginView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        username = request.data.get("username", "").strip()
        pin = request.data.get("pin", "")
        tenant_slug = request.data.get("tenant_slug", "").strip()

        qs = User.objects.filter(username=username, role=Role.STAFF, is_active=True)
        if tenant_slug:
            qs = qs.filter(tenant__slug=tenant_slug)
        users = list(qs.select_related("tenant"))
        if len(users) == 0:
            log_action(
                action="auth.staff_login_failed",
                message=f"Failed staff login for username '{username}'",
                request=request,
            )
            return Response({"detail": "Invalid credentials"}, status=status.HTTP_401_UNAUTHORIZED)
        if len(users) > 1:
            return Response(
                {"detail": "Multiple restaurants match this username. Provide tenant_slug."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        user = users[0]
        if user.tenant_id and not user.tenant.is_active:
            return Response({"detail": "Restaurant suspended"}, status=status.HTTP_403_FORBIDDEN)
        if not user.pin_hash or not check_password(pin, user.pin_hash):
            log_action(
                tenant=user.tenant,
                action="auth.staff_login_failed",
                message=f"Failed staff login for '{username}' (wrong PIN)",
                request=request,
            )
            return Response({"detail": "Invalid credentials"}, status=status.HTTP_401_UNAUTHORIZED)
        user.last_login_at = datetime.now(timezone.utc)
        user.save(update_fields=["last_login_at"])

        log_action(
            tenant=user.tenant,
            user=user,
            action="auth.staff_login",
            message=f"Staff '{user.username}' logged in",
            request=request,
        )
        return Response(_issue_tokens(user))


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user).data)
