"""Permission helpers shared by every app.

Staff pages need both ``is_staff`` and the specific model permission, so a
user who only has a permission row (without staff status) sees nothing private.
"""

from django.core.exceptions import PermissionDenied


def staff_can(user, perm):
    return bool(user.is_authenticated and user.is_staff and user.has_perm(perm))


def require_staff_perm(user, *perms):
    if not all(staff_can(user, perm) for perm in perms):
        raise PermissionDenied


def is_staff_member(user):
    return bool(user.is_authenticated and user.is_staff)
