"""Shared ordering for effort and keyword counts within one priority and fit band."""


def key(minutes, score, weight):
    """Prefer a smaller time cost, then less actual work, then more matches."""
    if minutes is None:
        return (0, 0, -score)
    return (minutes - weight * score, minutes, -score)
