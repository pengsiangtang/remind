"""Remind settings.

Edit the values below, save, then restart the daemon so it picks them up:

    Stop-ScheduledTask -TaskName "Remind Bedtime"
    Start-ScheduledTask -TaskName "Remind Bedtime"

The `remind` command reads this file every time it runs. If a value is invalid,
both the daemon and the command refuse to start and say what is wrong.
"""
from datetime import time

# ---------------------------------------------------------------- Bedtime schedule
# Local clock times, written time(hour, minute) on a 24-hour clock:
# time(23, 15) is 11:15 PM and time(0, 10) is 12:10 AM.
# Each stage must come after the one above it, starting after WAKE.

WIND_DOWN = time(23, 15)   # Wind-down notification.
GRAYSCALE = time(23, 30)   # The screen turns grayscale.
OVERLAY = time(23, 45)     # Countdown overlay, with an override button.
LOCK = time(23, 50)        # The screen locks, again every minute while you are active.
BLOCK = time(0, 10)        # Full-screen block, with an override button.
WAKE = time(7, 0)          # Everything stops; grayscale is cleared.

OVERLAY_SECONDS = 30       # How long the countdown overlay stays up.
LOCK_REPEAT_SECONDS = 60   # How often the screen locks again while you are active.

# ---------------------------------------------------------------- Overrides
OVERRIDES_PER_YEAR = 15
OVERRIDE_PHRASE = "I need an emergency extension"   # Typed to confirm on the overlay or block screen.
OVERRIDE_WARNING_MINUTES = 5   # Notification this long before the lock time you chose.
FINAL_BLOCK_MINUTES = 5        # After the lock time you chose, locks run this long, then the block
                               # screen appears with no override. During these minutes you can
                               # extend once more with `remind override`; after that it is final.

# ---------------------------------------------------------------- Eye breaks and reminders
EYE_BREAK_MINUTES = 20         # Continuous screen use before an eye break notification.
EYE_BREAK_RESET_MINUTES = 5    # This long without input counts as a break.
LATE_REMINDER_MINUTES = 2      # Reminders later than this wait until you are back, and say so.


# ---------------------------------------------------------------- Checks (no need to edit)
def _minutes_after_wake(value):
    return (value.hour * 60 + value.minute - WAKE.hour * 60 - WAKE.minute) % (24 * 60)


def _check():
    stages = [("WIND_DOWN", WIND_DOWN), ("GRAYSCALE", GRAYSCALE), ("OVERLAY", OVERLAY),
              ("LOCK", LOCK), ("BLOCK", BLOCK)]
    for name, value in stages + [("WAKE", WAKE)]:
        if not isinstance(value, time) or value.second or value.microsecond:
            raise ValueError(f"config.py: {name} must be written as time(hour, minute).")
    previous_name, previous = "WAKE", 0
    for name, value in stages:
        current = _minutes_after_wake(value)
        if current <= previous:
            raise ValueError(f"config.py: {name} must come after {previous_name} "
                             "(and every stage must come before the next WAKE).")
        previous_name, previous = name, current
    whole_numbers = {
        "OVERLAY_SECONDS": (OVERLAY_SECONDS, 5), "LOCK_REPEAT_SECONDS": (LOCK_REPEAT_SECONDS, 10),
        "OVERRIDES_PER_YEAR": (OVERRIDES_PER_YEAR, 0),
        "OVERRIDE_WARNING_MINUTES": (OVERRIDE_WARNING_MINUTES, 0),
        "FINAL_BLOCK_MINUTES": (FINAL_BLOCK_MINUTES, 1), "EYE_BREAK_MINUTES": (EYE_BREAK_MINUTES, 1),
        "EYE_BREAK_RESET_MINUTES": (EYE_BREAK_RESET_MINUTES, 1),
        "LATE_REMINDER_MINUTES": (LATE_REMINDER_MINUTES, 1),
    }
    for name, (value, minimum) in whole_numbers.items():
        if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
            raise ValueError(f"config.py: {name} must be a whole number of at least {minimum}.")
    if not isinstance(OVERRIDE_PHRASE, str) or not OVERRIDE_PHRASE.strip():
        raise ValueError("config.py: OVERRIDE_PHRASE must be some text.")


_check()
