class TenantMiddleware:
    """Attach request.tenant from authenticated user's tenant."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.tenant = None
        user = getattr(request, "user", None)
        if user and user.is_authenticated and hasattr(user, "tenant_id") and user.tenant_id:
            request.tenant = user.tenant
        response = self.get_response(request)
        return response
