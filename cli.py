"""The remind command."""
import sys
from datetime import datetime

import bedtime
import db
from parser import format_due, parse_reminder

HELP = """Usage: remind "TASK TIME"          Add a reminder (put the time at the end)
       remind list                 Show pending reminders and their IDs
       remind done ID              Mark a reminder as done
       remind delete ID            Delete a reminder
       remind status               Show tonight's bedtime stage and overrides left
       remind override "REASON"    Use an override and choose a later lock time tonight
                                   (or the one last extension, in the minutes after it)
       remind help                 Show this help

Settings such as bedtime times and overrides per year are in config.py.

Examples:
  remind "Submit report tomorrow at 4pm"
  remind "Take vitamins daily at 8am"
  remind "Call Mom weekly on Sunday at 6pm"
  remind "Check the oven in 25 minutes"

Quick capture: press Ctrl+Alt+R while the Remind daemon is running.
"""


def ask_lock_time(now, night):
    print(f"Lock the screen at what time tonight? ({bedtime.LOCK_TIME_HINT})")
    while True:
        try:
            text = input("Lock time: ")
        except EOFError:
            raise ValueError("Override cancelled: no lock time entered.") from None
        if not text.strip():
            raise ValueError("Override cancelled: no lock time entered.")
        try:
            return bedtime.resolve_lock_time(text, now, night)
        except ValueError as error:
            print(error)


def main(args):
    if not args or args in (["--help"], ["-h"], ["help"]):
        print(HELP, end="")
        return 0 if args else 2
    db.initialize()
    command, *values = args
    now = datetime.now()
    night = bedtime.night_date(now)
    if command in {"list", "status"} and values:
        raise ValueError(HELP.rstrip())
    if command == "list":
        rows = db.pending()
        for row in rows:
            repeat = f" ({row['recurrence']})" if row["recurrence"] else ""
            print(f'{row["id"]}  {format_due(datetime.fromisoformat(row["due_at"]))}  {row["message"]}{repeat}')
        if not rows:
            print("No pending reminders.")
    elif command in {"done", "delete"}:
        if len(values) != 1 or not values[0].isdecimal():
            raise ValueError(f"Usage: remind {command} ID")
        operation = db.done if command == "done" else db.delete
        if not operation(int(values[0])):
            raise ValueError(f"No matching {'pending ' if command == 'done' else ''}reminder.")
        print(f"Reminder {values[0]} {'completed' if command == 'done' else 'deleted'}.")
    elif command == "override":
        if not values or not " ".join(values).strip():
            raise ValueError('Usage: remind override "reason"')
        _, tonight, count = db.night_status(night, now.year)
        bedtime.check_extension(now, tonight)
        if not count:
            raise ValueError(f"0 overrides remaining for {now.year}")
        if tonight.uses:
            print("This is tonight's last extension. Whatever time you choose will be final.")
        lock_at = ask_lock_time(now, night)
        count = db.use_override(datetime.now(), night, " ".join(values), lock_at)
        print(f"Override active for the night of {night}. "
              f"{bedtime.describe_lock(lock_at, tonight.uses + 1)} "
              f"{count} overrides remaining for {now.year}.")
    elif command == "status":
        flags, tonight, count = db.night_status(night, now.year)
        print(f"{count} of {db.ANNUAL_LIMIT} overrides remaining for {now.year}")
        override = (f"{tonight.uses} used tonight ({bedtime.describe_lock(tonight.lock_at, tonight.uses)})"
                    if tonight.uses else "none tonight")
        print(f"Night {night} | stage {bedtime.stage(now, tonight)} | override {override}")
        for flag, label in (("toast_sent", "Wind-down toast sent"),
                            ("grayscale_applied", "Grayscale applied this night"),
                            ("overlay_shown", "Overlay shown")):
            print(f"{label}: {'yes' if flags[flag] else 'no'}")
    else:
        entry = parse_reminder(" ".join(args))
        reminder_id = db.add_reminder(**entry)
        print(f"Saved #{reminder_id}: {entry['message']} — {format_due(entry['due_at'])}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (ValueError, UnicodeError) as error:
        print(error, file=sys.stderr)
        sys.exit(2)
