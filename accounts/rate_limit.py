import time
from django.core.cache import cache

# Rate limiter settings
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_SECONDS = 900  # 15 minutes


def _get_cache_key(identifier, ip):
    ident = (identifier or 'unknown').strip().lower()
    client_ip = (ip or '127.0.0.1').strip()
    return f"attendsync_login_fail:{ident}:{client_ip}"


def record_failed_attempt(identifier, ip):
    """Increment failed login attempts for a given username + IP pair."""
    key = _get_cache_key(identifier, ip)
    data = cache.get(key)
    now = time.time()
    if data:
        attempts, first_time = data
        attempts += 1
        cache.set(key, (attempts, first_time), timeout=LOCKOUT_SECONDS)
        return attempts
    else:
        cache.set(key, (1, now), timeout=LOCKOUT_SECONDS)
        return 1


def is_rate_limited(identifier, ip):
    """Check if the user/IP is currently rate-limited due to excessive failures."""
    key = _get_cache_key(identifier, ip)
    data = cache.get(key)
    if not data:
        return False, 0
    attempts, first_time = data
    if attempts >= MAX_FAILED_ATTEMPTS:
        elapsed = time.time() - first_time
        remaining = max(1, int(LOCKOUT_SECONDS - elapsed))
        return True, remaining
    return False, 0


def clear_failed_attempts(identifier, ip):
    """Clear failed attempts upon successful authentication."""
    key = _get_cache_key(identifier, ip)
    cache.delete(key)

