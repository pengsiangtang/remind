"""Tk windows, operated only on the daemon's main thread."""
import tkinter as tk
from math import ceil
from time import monotonic

import bedtime
import config
import windows

BG = "#1c212b"
FG = "#f6f3ed"
MUTED = "#b6c2d2"


class Capture:
    def __init__(self, root, save):
        self.window = window = tk.Toplevel(root, bg=BG)
        window.overrideredirect(True)
        window.attributes("-topmost", True)
        self.entry = entry = tk.Entry(window, font=("Segoe UI", 19), bg=BG, fg=FG,
                                     insertbackground=FG, relief="flat")
        entry.pack(fill="x", padx=18, pady=(12, 5))
        width = min(620, window.winfo_screenwidth() - 32)
        self.message = tk.Label(window, text="Enter a reminder", bg=BG,
                                fg=MUTED, anchor="w", wraplength=width - 36, justify="left")
        self.message.pack(fill="x", padx=18)
        hint = tk.Label(window, text="Enter to save   •   Esc to cancel", bg=BG,
                        fg=MUTED, anchor="w", wraplength=width - 36, justify="left")
        hint.pack(fill="x", padx=18, pady=(2, 10))
        x = (window.winfo_screenwidth() - width) // 2
        y = window.winfo_screenheight() // 3
        window.geometry(f"+{x}+{y}")
        entry.configure(width=1)
        window.minsize(width, 1)
        window.bind("<Escape>", lambda event: window.destroy())
        window.after_idle(entry.focus_force)
        self.dismiss_timer = None

        def dismiss_at(deadline):
            remaining_ms = ceil((deadline - monotonic()) * 1000)
            if remaining_ms > 0:
                self.dismiss_timer = window.after(remaining_ms, dismiss_at, deadline)
            else:
                self.dismiss_timer = None
                window.destroy()

        def submit(event):
            try:
                confirmation = save(entry.get())
            except Exception as error:
                self.message.config(text=str(error))
                return
            self.message.config(text=confirmation)
            hint.config(text="Esc to close")
            entry.config(state="disabled")
            window.focus_force()
            dismiss_at(monotonic() + 10)

        def cancel_timer(event):
            if event.widget is window and self.dismiss_timer is not None:
                window.after_cancel(self.dismiss_timer)
                self.dismiss_timer = None

        window.bind("<Destroy>", cancel_timer, add="+")
        entry.bind("<Return>", submit)


class Overlay:
    def __init__(self, root, count, year, activate):
        self.windows = []
        self.labels = []
        self.dialog = None
        self.deadline = monotonic() + config.OVERLAY_SECONDS
        self.timer = None
        self.root = root
        self.activate = activate
        self.count = count
        self.year = year
        try:
            for bounds in windows.monitors():
                self.add_screen(bounds)
            if self.windows:
                self.windows[0].after_idle(self.windows[0].focus_force)
            self.tick()
        except Exception:
            self.close()
            raise

    def add_screen(self, bounds):
        window = tk.Toplevel(self.root, bg=BG)
        self.windows.append(window)
        window.overrideredirect(True)
        window.attributes("-topmost", True)
        window.protocol("WM_DELETE_WINDOW", lambda: None)
        window.bind("<Escape>", lambda event: "break")
        window.bind("<Alt-F4>", lambda event: "break")
        panel = tk.Frame(window, bg=BG)
        panel.place(relx=.5, rely=.5, anchor="center")
        tk.Label(panel, text="Time to get some sleep.", font=("Segoe UI", 32, "bold"),
                 bg=BG, fg=FG).pack()
        tk.Label(panel, text=f"Save your work before the screen locks at "
                             f"{bedtime.clock_text(bedtime.LOCK)}. It is blocked from "
                             f"{bedtime.clock_text(bedtime.BLOCK)}.",
                 font=("Segoe UI", 15), bg=BG, fg=MUTED).pack(pady=12)
        label = tk.Label(panel, font=("Segoe UI", 22), bg=BG, fg=FG)
        label.pack(pady=12)
        self.labels.append(label)
        tk.Button(panel, text=f"Emergency Override ({self.count} remaining for {self.year})",
                  command=lambda: self.prompt(window)).pack(pady=10)
        windows.position(window, bounds)

    def prompt(self, parent):
        if self.dialog and self.dialog.winfo_exists():
            self.dialog.lift()
            return
        self.dialog = override_dialog(parent, self.count, self.year, self.activate)

    def tick(self):
        self.timer = None
        remaining = max(0, int(self.deadline - monotonic() + .999))
        if not remaining:
            self.close()
            return
        for label in self.labels:
            label.config(text=f"{remaining}s")
        self.timer = self.root.after(200, self.tick)

    def close(self):
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None
        for window in self.windows:
            if window.winfo_exists():
                window.destroy()
        self.windows.clear()


def override_dialog(parent, count, year, activate):
    """The Emergency Override form shared by the overlay and the block screen."""
    dialog = tk.Toplevel(parent, padx=20, pady=16)
    dialog.title("Emergency Override")
    dialog.transient(parent)
    dialog.attributes("-topmost", True)
    if not count:
        tk.Label(dialog, text=f"0 overrides remaining for {year}").pack()
        return dialog
    tk.Label(dialog, text="Brief reason").pack(anchor="w")
    reason = tk.Entry(dialog, width=42)
    reason.pack(fill="x", pady=(0, 10))
    tk.Label(dialog, text=f"Lock the screen at ({bedtime.LOCK_TIME_HINT})").pack(anchor="w")
    lock_time = tk.Entry(dialog, width=42)
    lock_time.pack(fill="x", pady=(0, 10))
    tk.Label(dialog, text=f"{config.FINAL_BLOCK_MINUTES} minutes after that, the screen is "
                          "blocked for the night.", wraplength=340, justify="left").pack(anchor="w")
    tk.Label(dialog, text=f'Type “{bedtime.CONFIRMATION}” to confirm.').pack(anchor="w", pady=(10, 0))
    phrase = tk.Entry(dialog, width=42)
    phrase.pack(fill="x", pady=(0, 10))
    feedback = tk.Label(dialog, fg="#a52222", wraplength=340)
    feedback.pack()

    def submit(event=None):
        if phrase.get().strip() != bedtime.CONFIRMATION:
            feedback.config(text="The confirmation phrase did not match.")
            return
        try:
            activate(reason.get(), lock_time.get())
        except Exception as error:
            feedback.config(text=str(error))

    tk.Button(dialog, text="Activate override", command=submit).pack()
    dialog.bind("<Return>", submit)
    dialog.bind("<Escape>", lambda event: dialog.destroy())
    reason.focus_force()
    return dialog


class Block:
    """Full-screen, always-on-top screens on every monitor that stay up until closed.

    With activate, it offers an Emergency Override; without it (final), it offers nothing."""

    def __init__(self, root, count, year, activate=None, final_text=""):
        self.root = root
        self.count = count
        self.year = year
        self.activate = activate
        self.final_text = final_text
        self.windows = []
        self.bounds = []
        self.dialog = None
        self.timer = None
        try:
            self.build()
            self.enforce()
        except Exception:
            self.close()
            raise

    @property
    def final(self):
        return self.activate is None

    def build(self):
        for window in self.windows:
            if window.winfo_exists():
                window.destroy()
        self.windows.clear()
        self.bounds = windows.monitors()
        for bounds in self.bounds:
            self.add_screen(bounds)

    def add_screen(self, bounds):
        window = tk.Toplevel(self.root, bg=BG, cursor="arrow")
        self.windows.append(window)
        window.overrideredirect(True)
        window.attributes("-topmost", True)
        window.protocol("WM_DELETE_WINDOW", lambda: None)
        for sequence in ("<Escape>", "<Alt-F4>", "<Alt-Tab>"):
            window.bind(sequence, lambda event: "break")
        panel = tk.Frame(window, bg=BG)
        panel.place(relx=.5, rely=.5, anchor="center")
        tk.Label(panel, text="The screen is blocked for the night.",
                 font=("Segoe UI", 32, "bold"), bg=BG, fg=FG).pack()
        detail = self.final_text or "Go to sleep."
        tk.Label(panel, text=f"{detail} It unlocks at {bedtime.clock_text(bedtime.WAKE)}.",
                 font=("Segoe UI", 15), bg=BG, fg=MUTED, wraplength=900).pack(pady=12)
        if not self.final:
            tk.Button(panel, text=f"Emergency Override ({self.count} remaining for {self.year})",
                      command=lambda: self.prompt(window)).pack(pady=10)
        windows.position(window, bounds)

    def prompt(self, parent):
        if self.dialog and self.dialog.winfo_exists():
            self.dialog.lift()
            return
        self.dialog = override_dialog(parent, self.count, self.year, self.activate)

    def enforce(self):
        """Keep the block on top of everything, on every monitor, twice a second."""
        self.timer = None
        if windows.monitors() != self.bounds or not all(w.winfo_exists() for w in self.windows):
            self.build()
        for window in self.windows:
            window.attributes("-topmost", True)
            window.lift()
        if self.dialog and self.dialog.winfo_exists():
            self.dialog.attributes("-topmost", True)
            self.dialog.lift()
        elif self.windows:
            self.windows[0].focus_force()
        self.timer = self.root.after(500, self.enforce)

    def close(self):
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None
        for window in self.windows:
            if window.winfo_exists():
                window.destroy()
        self.windows.clear()
