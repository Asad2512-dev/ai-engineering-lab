"""Small dependency-free numeric helpers for experiments."""

def clamp(value: int, lower: int, upper: int) -> int:
    """Clamp an integer to the inclusive [lower, upper] interval."""
    if lower > upper:
        raise ValueError("lower must be less than or equal to upper")
    return max(lower, min(value, upper))
