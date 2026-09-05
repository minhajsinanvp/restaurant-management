"""JWT auth that rejects tokens when user.token_version was bumped (revoke)."""

from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken


class VersionedJWTAuthentication(JWTAuthentication):
    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        claim_tv = validated_token.get("tv", 0)
        try:
            claim_tv = int(claim_tv)
        except (TypeError, ValueError):
            claim_tv = 0
        current = int(getattr(user, "token_version", 0) or 0)
        if claim_tv != current:
            raise InvalidToken("Session revoked. Please sign in again.")
        if not user.is_active:
            raise InvalidToken("Account deactivated.")
        return user
