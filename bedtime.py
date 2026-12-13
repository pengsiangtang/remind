"""Local wall-clock bedtime stages shared by the daemon and CLI."""
import re
from datetime import date, datetime, time, timedelta
from typing import NamedTuple, Optional

import config

WAKE = config.WAKE
WIND_DOWN = config.WIND_DOWN
GRAYSCALE = config.GRAYSCALE
OVERLAY = config.OVERLAY
LOCK = config.LOCK
BLOCK = config.BLOCK
CONFIRMATION = config.OVERRIDE_PHRASE
FINAL_BLOCK = timedelta(minutes=config.FINAL_BLOCK_MINUTES)
OVERRIDES_PER_NIGHT = 2   # one override, plus one last extension during the final minutes
TIME_PATTERN = re.compile(r"(\d{1,2})(?::?(\d{2}))?(am|pm|a|p)?")

# Stages, in order through the night. After an override the night uses override → grace → final.
LOCKING = {"lock", "block", "grace", "final"}   # the screen locks every minute
BLOCKING = {"block", "final"}                   # the full-screen block is up


class Tonight(NamedTuple):
    """Overrides used for one night: the latest lock time chosen, and how many were used."""
    lock_at: Optional[datetime] = None
    uses: int = 0


def clock_text(value):
    return value.strftime("%I:%M %p").lstrip("0")


LOCK_TIME_HINT = f"after {clock_text(LOCK)}, up to {clock_text(WAKE)}, e.g. 12:30am or 1am"


def _seconds_after_wake(value):
    seconds = value.hour * 3600 + value.minute * 60 + value.second
    return (seconds - WAKE.hour * 3600 - WAKE.minute * 60) % 86400


def night_date(now):
    return (now.date() - timedelta(days=now.time() < WAKE)).isoformat()


def night_start(night):
    return datetime.combine(date.fromisoformat(night), WAKE)


def night_time(night, clock):
    """The datetime of a clock time during a night (from WAKE on the night's date to the next WAKE)."""
    return night_start(night) + timedelta(seconds=_seconds_after_wake(clock))


def wake_time(night):
    return night_start(night) + timedelta(days=1)


def resolve_lock_time(text, now, night):
    """Turn a clock time such as "12:30am" or "1" into the override's lock datetime."""
    cleaned = text.lower().replace(".", "").replace(" ", "")
    if cleaned == "midnight":
        cleaned = "12am"
    match = TIME_PATTERN.fullmatch(cleaned)
    if not match:
        raise ValueError(f"Could not read that time. Use a time {LOCK_TIME_HINT}.")
    hour, minute, suffix = int(match[1]), int(match[2] or 0), match[3]
    if minute > 59:
        raise ValueError("Minutes must be 00–59.")
    if suffix:
        if not 1 <= hour <= 12:
            raise ValueError("Use an hour from 1 to 12 with am/pm.")
        hours = [hour % 12 + (12 if suffix.startswith("p") else 0)]
    elif hour > 23:
        raise ValueError("Hours must be 0–23.")
    else:
        hours = [hour] if hour == 0 or hour > 12 else [hour % 12, hour % 12 + 12]
    default_lock, wake = night_time(night, LOCK), wake_time(night)
    earliest = max(now, default_lock)
    for candidate in hours:
        clock = time(candidate, minute)
        lock_at = wake if clock == WAKE else night_time(night, clock)
        if earliest < lock_at <= wake:
            return lock_at
    raise ValueError(f"Pick a later time that is {LOCK_TIME_HINT}"
                     f"{'' if earliest == default_lock else ', and after ' + clock_text(now)}.")


def check_extension(now, tonight):
    """Raise ValueError if another override is not allowed right now."""
    if tonight.uses == 0:
        return
    final_at = tonight.lock_at + FINAL_BLOCK
    if tonight.uses >= OVERRIDES_PER_NIGHT:
        raise ValueError("Tonight's last extension is already used. The block at "
                         f"{clock_text(final_at)} is final.")
    if now < tonight.lock_at:
        raise ValueError(f"An override is already active until {clock_text(tonight.lock_at)}. "
                         f"You can extend once more between {clock_text(tonight.lock_at)} "
                         f"and {clock_text(final_at)}.")
    if now >= final_at:
        raise ValueError(f"The chance to extend ended at {clock_text(final_at)}. "
                         "Tonight's block is final.")


def describe_lock(lock_at, uses):
    if lock_at.time() == WAKE:   # lock times never exceed the night's wake time
        return f"No lock tonight; the normal schedule resumes at {clock_text(WAKE)}."
    final_at = lock_at + FINAL_BLOCK
    text = (f"Screen locks at {clock_text(lock_at)} and is blocked for the night at "
            f"{clock_text(final_at)}.")
    if uses >= OVERRIDES_PER_NIGHT:
        return text + " This is final."
    return (text + f" Between {clock_text(lock_at)} and {clock_text(final_at)} you can extend "
                   "once more with remind override.")


def base_stage(now):
    current = _seconds_after_wake(now.time())
    stages = [("block", BLOCK), ("lock", LOCK), ("overlay", OVERLAY),
              ("grayscale", GRAYSCALE), ("toast", WIND_DOWN)]
    for name, start in stages:
        if current >= _seconds_after_wake(start):
            return name
    return "day"


def stage(now, tonight=None):
    """The bedtime stage, taking tonight's overrides into account."""
    base = base_stage(now)
    if base == "day" or tonight is None or not tonight.uses:
        return base
    if now < tonight.lock_at:
        return "override"
    if now < tonight.lock_at + FINAL_BLOCK:
        return "grace"
    return "final"
