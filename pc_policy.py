"""Adapt private PC Pilot evidence to the offline ZMath Code decision kernels.

The generated module receives only comparisons and numeric scroll positions.
Input, window checks and permissions stay with the platform-specific tools.
"""
from pc_policy_zm import zmath_call


def receipt_sample(previous, current, count, truncated):
    """Keep accessibility identities private. ZMath sees numeric evidence only."""
    valid = current is not None and truncated is False
    same = valid and previous == current
    return zmath_call('receipt_sample', int(valid), count, int(same))


def stable_readback(probe, pause):
    """Poll one control. Never repeat an input to obtain a confirmation."""
    observations = []
    for attempt in range(1, 6):
        if attempt > 1:
            pause()
        value = probe()
        observations.append(int(value) if type(value) is bool else -1)
        streak = zmath_call('field_window', observations)
        if streak == 3:
            return True
        if streak == -2:
            return False
        if streak not in (0, 1, 2):
            return None
    return None


def checkbox_change(first, latest, desired):
    """Use only known binary states. A changed or unknown state cannot trigger a toggle."""
    def bit(value):
        return int(value) if type(value) in (bool, int) and value in (0, 1) else -1
    action = zmath_call('checkbox_change', bit(first), bit(latest), bit(desired))
    if action not in (0, 1):
        raise ValueError('The checkbox state changed or is unavailable. Inspect the control again.')
    return action == 1


def scroll_sample(start, previous, current, forward, streak):
    """Compare provider positions at a fixed precision of one millionth of a percent."""
    def units(percent):
        if type(percent) not in (float, int) or not 0 <= percent <= 100:
            return -1
        return round(percent * 1_000_000)
    return zmath_call('scroll_sample', units(start), units(previous), units(current),
                      1 if forward else -1, streak)
