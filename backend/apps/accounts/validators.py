from apps.accounts.models import User


def restaurant_username_taken(username: str, *, exclude_user_id=None) -> bool:
    """Return True if username is already used by any restaurant account."""
    qs = User.objects.filter(username=username, tenant__isnull=False)
    if exclude_user_id:
        qs = qs.exclude(id=exclude_user_id)
    return qs.exists()
