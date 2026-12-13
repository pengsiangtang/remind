"""Single-process Windows reminder daemon. Run with pythonw.exe after setup."""
import argparse
import logging
import tkinter as tk
from datetime import datetime, timedelta
from logging.handlers import RotatingFileHandler
from pathlib import Path
from queue import Empty, SimpleQueue
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4

from pynput import keyboard
from winotify import Notification, audio

import bedtime
import config
import db
import ui
import windows
from parser import format_due, parse_reminder

clock = bedtime.clock_text
WIND_DOWN_MESSAGE = (f"{clock(config.WIND_DOWN)} — Time to wind down. The screen locks at "
                     f"{clock(config.LOCK)} and is blocked at {clock(config.BLOCK)}.")
OVERRIDE_WARNING = timedelta(minutes=config.OVERRIDE_WARNING_MINUTES)
LOCK_REPEAT = config.LOCK_REPEAT_SECONDS
EYE_BREAK_AFTER = config.EYE_BREAK_MINUTES * 60
EYE_BREAK_RESET = config.EYE_BREAK_RESET_MINUTES * 60
EYE_BREAK_MESSAGE = (f"You've been on the screen for {config.EYE_BREAK_MINUTES} minutes. "
                     "Look at something 20 feet (6 m) away for 20 seconds.")


def late_text(due, now):
    clock = due.strftime("%I:%M %p").lstrip("0")
    if due.date() == now.date():
        return clock
    if (now.date() - due.date()).days == 1:
        return f"yesterday {clock}"
    return f"{due.strftime('%a %b')} {due.day}, {clock}"


def toast_text(message):
    # Winotify embeds the message in XML CDATA inside a PowerShell here-string.
    message = " ".join(message.split())[:1000]
    message = "".join(
        char for char in message
        if "\x20" <= char <= "\ud7ff" or "\ue000" <= char <= "\ufffd" or char >= "\U00010000"
    )
    return message.replace("]]>", "]]]]><![CDATA[>").replace("`", "``").replace("$", "`$")


class Daemon:
    def __init__(self, root, dry_run, simulated):
        self.root = root
        self.dry_run = dry_run
        self.simulated = simulated
        self.started = monotonic()
        self.capture = None
        self.overlay = None
        self.block = None
        self.blocking = False   # read by the keyboard hook thread
        self.color = None
        self.gray = None
        self.next_reminder = 0
        self.next_lock = 0
        self.next_bedtime = 0
        self.next_gray_attempt = 0
        self.override_warned = None
        self.grace_warned = None
        self.screen_since = None
        self.last_eye_check = None
        self.next_eye_check = 0
        self.captures = SimpleQueue()

    def now(self):
        if self.simulated is not None:
            return self.simulated + timedelta(seconds=monotonic() - self.started)
        return datetime.now()

    def notify(self, title, message, priority=False):
        if self.dry_run:
            logging.info("%s%s: %s", "[priority, silent] " if priority else "", title, message)
            return
        if priority:
            windows.show_toast(title, message, uuid4().hex[:16], priority=True, silent=True)
            return
        toast = Notification(app_id="Remind", title=title, msg=toast_text(message))
        toast.tag = uuid4().hex[:16]
        toast.set_audio(audio.Default, loop=False)
        toast.show()

    def grayscale(self, enabled):
        if enabled == self.gray:
            return
        if self.dry_run:
            logging.info("Grayscale %s", "enabled" if enabled else "disabled")
        else:
            if self.color is None:
                self.color = windows.ScreenColor()
            self.color.set(enabled)
        self.gray = enabled

    def save(self, raw):
        entry = parse_reminder(raw)
        db.add_reminder(**entry)
        return f"Saved: {entry['message']} — {format_due(entry['due_at'])}"

    def open_capture(self):
        if (self.overlay and self.overlay.windows) or self.blocking:
            return
        if self.capture and self.capture.window.winfo_exists():
            self.capture.window.lift()
            self.capture.entry.focus_force()
            return
        self.capture = ui.Capture(self.root, self.save)

    def activate(self, reason, lock_text):
        now = self.now()
        night = bedtime.night_date(now)
        lock_at = bedtime.resolve_lock_time(lock_text, now, night)
        db.use_override(now, night, reason, lock_at)
        self.close_screens()
        try:
            self.grayscale(False)
        except OSError:
            logging.exception("Grayscale reset failed; retrying on the next bedtime check.")

    def deliver_reminders(self):
        """Hold reminders while the screen is locked, and hold late ones until you are back."""
        if self.dry_run:
            locked, present = False, True
        else:
            try:
                locked = windows.locked()
            except OSError:
                locked = False  # never hold reminders forever because the check failed
            present = not locked and windows.active()
        if locked:
            return

        def send(message, late_due):
            if late_due is not None:
                message = f"{message} (was due {late_text(late_due, datetime.now())})"
            self.notify("Reminder", message)

        db.deliver(datetime.now(), send, present)

    def eye_break_tick(self, tick, idle):
        """Count continuous screen use and send an eye break every 20 minutes of it."""
        # A long gap between checks means the PC was asleep, which also counts as a break.
        slept = self.last_eye_check is not None and tick - self.last_eye_check >= EYE_BREAK_RESET
        self.last_eye_check = tick
        if idle >= EYE_BREAK_RESET or slept:
            self.screen_since = None
            return
        if self.screen_since is None:
            self.screen_since = tick
        elif tick - self.screen_since >= EYE_BREAK_AFTER:
            self.screen_since = tick
            if not self.blocking:
                self.notify("Eye break", EYE_BREAK_MESSAGE, priority=True)

    def close_screens(self):
        if self.overlay:
            self.overlay.close()
        self.close_block()

    def close_block(self):
        self.blocking = False
        if self.block:
            self.block.close()
            self.block = None

    def show_block(self, final, count, year):
        if self.block and self.block.windows and self.block.final == final:
            return
        self.close_block()
        if self.capture and self.capture.window.winfo_exists():
            self.capture.window.destroy()
        text = "Tonight's extra time is over, and this is final." if final else ""
        self.block = ui.Block(self.root, count, year, None if final else self.activate, text)
        self.blocking = True

    def override_notices(self, now, tonight, active):
        lock_at = tonight.lock_at
        final_at = lock_at + bedtime.FINAL_BLOCK
        if (now < lock_at and lock_at - now <= OVERRIDE_WARNING and active
                and self.override_warned != lock_at):
            self.notify("Override ending soon", f"The screen locks at {clock(lock_at)}, then is "
                        f"blocked for the night at {clock(final_at)}. Save your work.", priority=True)
            self.override_warned = lock_at
        if lock_at <= now < final_at and self.grace_warned != lock_at:
            if tonight.uses < bedtime.OVERRIDES_PER_NIGHT:
                message = (f"The screen locks every minute and is blocked for the night at "
                           f"{clock(final_at)}. For one last extension, run remind override "
                           f"in a terminal before {clock(final_at)}.")
            else:
                message = (f"Final: the screen locks every minute and is blocked for the night "
                           f"at {clock(final_at)}.")
            self.notify("Override time is up", message, priority=True)
            self.grace_warned = lock_at

    def bedtime_tick(self, now, tick):
        if bedtime.stage(now) == "day":
            self.grayscale(False)
            self.next_lock = 0
            self.close_screens()
            return

        night = bedtime.night_date(now)
        flags, tonight, count = db.night_status(night, now.year)
        stage = bedtime.stage(now, tonight)
        active = self.dry_run or windows.active()
        if tonight.uses:
            self.override_notices(now, tonight, active)
        if stage == "override":
            self.close_screens()
            self.grayscale(False)
            return

        if stage == "toast":
            self.grayscale(False)
        if stage in bedtime.LOCKING and self.overlay:
            self.overlay.close()
        if active and stage == "toast" and not flags["toast_sent"]:
            self.notify("Wind down", WIND_DOWN_MESSAGE)
            db.mark(night, "toast_sent")

        if (active and stage in {"grayscale", "overlay"} | bedtime.LOCKING
                and self.gray is not True and tick >= self.next_gray_attempt):
            try:
                self.grayscale(True)
                db.mark(night, "grayscale_applied")
            except OSError:
                self.next_gray_attempt = tick + 15
                logging.exception("Grayscale unavailable.")
        if active and stage == "overlay" and not flags["overlay_shown"]:
            if self.capture and self.capture.window.winfo_exists():
                self.capture.window.destroy()
            self.overlay = ui.Overlay(self.root, count, now.year, self.activate)
            db.mark(night, "overlay_shown")

        if stage in bedtime.BLOCKING:
            self.show_block(stage == "final", count, now.year)
        else:
            self.close_block()

        filling_override = bool(self.block and self.block.dialog and self.block.dialog.winfo_exists())
        if stage in bedtime.LOCKING and tick >= self.next_lock and not filling_override:
            self.next_lock = tick + LOCK_REPEAT if active else tick
            if active:
                # Serialize the final override check and lock request with CLI overrides.
                with db.connect() as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    if bedtime.stage(now, db.tonight(conn, night)) not in bedtime.LOCKING:
                        return
                    if self.dry_run:
                        logging.info("Would lock the workstation.")
                    else:
                        windows.lock()

    def poll(self):
        tick = monotonic()
        now = self.now()
        try:
            try:
                self.captures.get_nowait()
            except Empty:
                pass
            else:
                self.open_capture()
            if tick >= self.next_bedtime:
                self.next_bedtime = tick + 1
                try:
                    self.bedtime_tick(now, tick)
                except Exception:
                    logging.exception("Bedtime check failed.")
            if tick >= self.next_eye_check:
                self.next_eye_check = tick + 5
                try:
                    self.eye_break_tick(tick, 0 if self.dry_run else windows.idle_seconds())
                except Exception:
                    logging.exception("Eye break check failed.")
            if tick >= self.next_reminder:
                self.next_reminder = tick + 5
                try:
                    self.deliver_reminders()
                except Exception:
                    logging.exception("Reminder delivery failed.")
        finally:
            self.root.after(150, self.poll)


def run(args):
    handle = windows.single_instance("preview" if args.dry_run else "daemon")
    if not handle:
        return
    daemon = None
    hotkey = None
    try:
        db.initialize()
        if not args.dry_run:
            try:
                windows.register_app()
            except OSError:
                logging.exception("Could not register the Remind notification identity.")
        windows.enable_per_monitor_dpi()
        root = tk.Tk()
        root.withdraw()
        daemon = Daemon(root, args.dry_run, args.at)
        if not args.dry_run:
            def key_filter(message, data):
                # While the block screen is up, swallow shortcuts that would get around it.
                if daemon.blocking and windows.escape_shortcut(data.vkCode, data.flags):
                    hotkey.suppress_event()

            hotkey = keyboard.GlobalHotKeys({"<ctrl>+<alt>+r": lambda: daemon.captures.put(True)},
                                            win32_event_filter=key_filter)
            hotkey.start()
        if args.capture:
            daemon.captures.put(True)
        if args.seconds is not None:
            root.after(args.seconds * 1000, root.quit)
        root.after(0, daemon.poll)
        root.mainloop()
        root.destroy()
    finally:
        if hotkey:
            hotkey.stop()
        try:
            if daemon and daemon.color:
                daemon.color.close()
        finally:
            windows.kernel32.CloseHandle(handle)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--at", type=datetime.fromisoformat, help="Simulated local date and time")
    parser.add_argument("--seconds", type=int, help="Automatically stop a preview")
    parser.add_argument("--capture", action="store_true", help="Open the capture box in a preview")
    args = parser.parse_args()
    if not args.dry_run and (args.at is not None or args.seconds is not None or args.capture):
        parser.error("--at, --seconds and --capture require --dry-run")
    if args.at and args.at.tzinfo is not None:
        parser.error("--at takes a local time without an offset")
    if args.seconds is not None and args.seconds < 1:
        parser.error("--seconds must be positive")
    if args.dry_run:
        logging.basicConfig(level=logging.INFO, format="%(message)s")
        with TemporaryDirectory(prefix="remind-preview-") as temp:
            db.DB_PATH = Path(temp) / "reminders.db"
            run(args)
    else:
        db.DATA_DIR.mkdir(parents=True, exist_ok=True)
        log = RotatingFileHandler(db.DATA_DIR / "daemon.log", maxBytes=250_000, backupCount=1,
                                  encoding="utf-8")
        logging.basicConfig(level=logging.INFO, handlers=[log],
                            format="%(asctime)s %(levelname)s %(message)s")
        try:
            run(args)
        except Exception:
            logging.exception("Daemon stopped unexpectedly.")
            raise


if __name__ == "__main__":
    main()
