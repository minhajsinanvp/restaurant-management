from __future__ import annotations

from rest_framework.permissions import BasePermission


class IsPlatformSuperuser(BasePermission):
    """MeelMate ops — Django superuser token, no shop slug."""

    message = "Platform superuser required."

    def has_permission(self, request, view) -> bool:
        user = getattr(request, "user", None)
        return bool(user and user.is_authenticated and user.is_superuser)


class HasPlanFeature(BasePermission):
    """
    Gate endpoints by PlanFeature key.

    Usage on a view:
        required_feature = "billing.pos"
        permission_classes = [IsAuthenticated, HasPlanFeature]
    """

    message = "Plan does not include this feature."

    def has_permission(self, request, view) -> bool:
        feature_key = getattr(view, "required_feature", None)
        if not feature_key:
            return True
        tenant = getattr(request, "tenant", None)
        if tenant is None:
            return False
        return tenant.has_feature(feature_key)
