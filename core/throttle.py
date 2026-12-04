"""Small cache-based limits for expensive or sensitive actions.

The default cache is per process (LocMemCache). That is enough for a single
server process; use a shared cache such as Redis when running several workers.
"""

from django.core.cache import cache

LOGIN_MAX_FAILURES = 5
LOGIN_WINDOW_SECONDS = 15 * 60
SOLVER_LOCK_SECONDS = 120


def _login_key(request, username):
    ip = request.META.get('REMOTE_ADDR', '')
    return f'tawazon:login-fail:{ip}:{(username or "").strip().lower()}'


def login_blocked(request, username):
    return cache.get(_login_key(request, username), 0) >= LOGIN_MAX_FAILURES


def record_login_failure(request, username):
    key = _login_key(request, username)
    if not cache.add(key, 1, LOGIN_WINDOW_SECONDS):
        try:
            cache.incr(key)
        except ValueError:
            cache.set(key, 1, LOGIN_WINDOW_SECONDS)


def clear_login_failures(request, username):
    cache.delete(_login_key(request, username))


class SolverLock:
    """Allow one optimization run at a time in this process."""

    key = 'tawazon:solver-lock'

    def __enter__(self):
        self.acquired = cache.add(self.key, 1, SOLVER_LOCK_SECONDS)
        return self.acquired

    def __exit__(self, *exc):
        if self.acquired:
            cache.delete(self.key)
        return False
