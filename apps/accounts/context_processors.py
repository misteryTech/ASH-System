from .permissions import permissions_for


def permissions(request):
    """`can.<permission>` (e.g. can.inventory_manage) for menus and buttons."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"can": {}}
    return {"can": permissions_for(user, request)}


def system_version(request):
    """`system_version` for Administrators only; empty for everyone else."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated or not user.is_administrator:
        return {}
    from config.version import VERSION

    return {"system_version": VERSION}
