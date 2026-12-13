# Remind

Remind is a Windows reminder app that runs quietly in the background. It does three things:

- **Reminders.** Type `remind "Call Mom tomorrow at 6pm"`, or press **Ctrl+Alt+R**, and you get a Windows notification at that time.
- **Eye breaks.** After 20 minutes of continuous screen use, a silent notification reminds you to rest your eyes.
- **Bedtime.** From 11:15 PM it nudges you to wind down, turns the screen gray, locks it every minute from 11:50 PM, and blocks the screen from 12:10 AM until 7 AM. You get a limited number of overrides per year.

Every time and limit can be changed in `config.py`. See [Change the settings](#change-the-settings).

## Set up on a Windows computer

### What you need

- Windows 10 or 11.
- **64-bit Python 3.10 or newer.** Download it from [python.org/downloads](https://www.python.org/downloads/). In the installer, keep **tcl/tk and IDLE** ticked (it is by default) and tick **Add python.exe to PATH**.
- **Git**, to download the project and get updates: [git-scm.com](https://git-scm.com/download/win), or [GitHub Desktop](https://desktop.github.com/).

### 1. Download the project

Put it somewhere permanent, such as your Documents folder. Remind runs from this folder, so don't move or delete it after setup. In PowerShell:

```powershell
cd $HOME\Documents
git clone <repository-url> remind
cd remind
```

Replace `<repository-url>` with the link from the repository's green **Code** button on GitHub. With GitHub Desktop, use **File → Clone repository** instead, then open PowerShell in the cloned folder.

### 2. Run the installer

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -StartNow
```

This takes a minute or two. It:

- creates a private Python environment in `.venv` and installs the packages in `requirements.txt`
- adds the folder to your PATH, so the `remind` command works in any terminal
- registers **Remind Bedtime** in Task Scheduler, so Remind starts every time you sign in (on battery too)
- adds a **Remind** Start menu shortcut, which Windows needs before it lets Remind's notifications through Do Not Disturb
- starts Remind now (that is what `-StartNow` does)

Close and reopen your terminal afterwards so it finds the `remind` command. Until then, `.\remind.bat` works from this folder.

### 3. Let notifications through

1. Open **Settings → System → Notifications** and make sure notifications are on for **Remind**.
2. If you use Do Not Disturb, go to **Do not disturb → Set priority notifications → Add apps** and add **Remind**. If Remind is not in the list, close Settings completely and reopen it.

### 4. Check it works

```powershell
remind status
remind "Test reminder in 1 minute"
```

`remind status` shows tonight's bedtime stage and how many overrides are left. A notification should appear about a minute after the second command. Run `remind` on its own to see every command.

### Update to a newer version

In the project folder, get the latest code and restart Remind so it runs it:

```powershell
git pull
Stop-ScheduledTask -TaskName "Remind Bedtime"
Start-ScheduledTask -TaskName "Remind Bedtime"
```

If `requirements.txt` changed in the update, run the installer from step 2 again instead of restarting.

Your reminders, override history and tonight's bedtime state are stored on each computer in `%LOCALAPPDATA%\Remind\reminders.db`, not in the project folder. They are never uploaded with the code, and each computer keeps its own. The background log is `%LOCALAPPDATA%\Remind\daemon.log`.

### Change the settings

All timings and limits are in **`config.py`** in the project folder, with a comment on each. Open it in any text editor (Notepad works). You can change:

- the bedtime schedule: wind-down, grayscale, overlay, lock, block and wake times
- how long the overlay stays up and how often the screen relocks
- overrides per year, the confirmation phrase, and the warning and final-block minutes
- the eye-break interval and when a reminder counts as late

Times are written on a 24-hour clock, for example `time(23, 15)` for 11:15 PM and `time(0, 10)` for 12:10 AM. Save the file, then restart Remind:

```powershell
Stop-ScheduledTask -TaskName "Remind Bedtime"
Start-ScheduledTask -TaskName "Remind Bedtime"
```

The `remind` command reads `config.py` every time it runs. If a value is invalid, for example the block time set before the lock time, Remind refuses to start and names the setting to fix. Changes to `config.py` are part of the code, so they travel with `git pull`.

### Stop or uninstall

To stop Remind until you start it again, run `Stop-ScheduledTask -TaskName "Remind Bedtime"`. To uninstall it, run these, then delete the project folder and remove it from your user PATH in **Settings → System → About → Advanced system settings → Environment Variables**:

```powershell
Unregister-ScheduledTask -TaskName "Remind Bedtime" -Confirm:$false
Remove-Item "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Remind.lnk"
```

If you stop Remind while the screen is gray, clear it with this command from the project folder:

```powershell
.\.venv\Scripts\python.exe -c "from windows import ScreenColor; ScreenColor().close()"
```

## Capture and manage reminders

```powershell
remind "Submit report tomorrow at 4pm"
remind "Take vitamins daily at 8am"
remind "Call Mom weekly on Sunday at 6pm"
remind "Check the oven in 25 minutes"
remind list
remind done 1
remind delete 1
remind status
remind override "Finishing an urgent incident handoff"
```

Press **Ctrl+Alt+R** for quick capture. Press Enter to save or Esc to close. Use Windows Notifications settings to allow banners and sound for Remind. The daemon checks due reminders every 5 seconds. A one-time reminder moves to done after dispatch. A repeating reminder advances to its next future occurrence after dispatch. If the PC was asleep for multiple occurrences, it sends one catch-up toast.

Reminders are never sent while the screen is locked. A reminder more than 2 minutes late, for example because the PC was asleep, off or locked, waits until you are signed in and have used the keyboard or mouse in the last minute. It then shows with its original time, such as `Submit report (was due 3:00 PM)`. A reminder that comes due while you are signed in but idle, such as during a video, still shows on time.

English time expressions go at the end. Use YYYY-MM-DD for unambiguous dates. Dates without a time default to 9 AM, or 9 PM for “tonight.”

## Eye breaks

After 20 minutes of continuous screen use, Remind sends a silent **Eye break** notification asking you to look at something about 20 feet (6 m) away for 20 seconds. Screen use means Windows is recording keyboard or mouse input. Five minutes with no input, a locked screen or sleep counts as a break and restarts the count. Watching a video without touching the mouse or keyboard for five minutes also restarts it.

Eye breaks are marked as important notifications so they can show while Do Not Disturb is on. In Windows 11, allow this once: open **Settings → System → Notifications → Remind** and turn on important notifications, or add Remind under **Do not disturb → Set priority notifications → Add apps**. Windows lists Remind there only because setup adds a **Remind** Start menu shortcut tagged with Remind's notification ID. If Remind is missing, run `.\shortcut.ps1` from this folder, then close and reopen Settings. Opening the shortcut starts the daemon if it is not already running.

## Bedtime

The times below are the defaults in `config.py`.

| Local time | Action |
| --- | --- |
| 11:15–11:29 PM | Send the wind-down toast once while you are active. |
| 11:30–11:44 PM | Enable desktop grayscale. It also catches up later that night when you are active. |
| 11:45–11:49 PM | Show a 30-second overlay on all monitors once, with an Emergency Override button. |
| 11:50 PM–12:09 AM | Request a workstation lock and repeat at 60-second intervals while active. |
| 12:10–6:59 AM | Block the screen: a full-screen window on every monitor, kept on top, with an Emergency Override button. Locks continue, paused while the override form is open. |
| 7:00 AM | Remove the block and clear Remind’s desktop grayscale effect. |

Active means Windows has recorded input within the last 60 seconds. If you first become active less than 30 seconds before 11:50 PM, the scheduled lock takes precedence over the countdown. Grayscale uses the Windows [full-screen desktop color transform](https://learn.microsoft.com/en-us/windows/win32/api/magnification/nf-magnification-magsetfullscreencoloreffect). The daemon clears its effect at wake time, on an override, and on startup outside the grayscale window.

While the block screen is up, Remind swallows the Windows keys, Alt+Tab, Alt+Esc, Alt+F4, Ctrl+Esc and Ctrl+Shift+Esc, and puts itself back on top twice a second, including when monitors change. No app can block Ctrl+Alt+Del, so the block stops casual use but not someone determined to end the Remind process.

### Overrides

An override costs one of the annual uses (15 by default) and needs a reason and a lock time between 11:50 PM and 7:00 AM, such as `12:30am` or `1am`. You can use one from the 11:45 overlay, the block screen, or `remind override "reason"`. The overlay and block screen also ask for the phrase `I need an emergency extension`.

1. Until your chosen time, grayscale is cleared and nothing is enforced. Five minutes before it, you get a priority notification.
2. At your chosen time, you get a priority notification, grayscale returns and the screen locks every minute.
3. Five minutes later, the block screen appears with no override button. It is final until 7 AM.

During those five minutes you can extend once more with `remind override "reason"` in a terminal. That costs another annual use, and the new time is final: the same five minutes of locks follow, then the final block, with no further extension. Choosing `7am` means no lock that night.

During the day, the CLI reserves the upcoming night. After midnight and before 7 AM, it covers the night that started the previous evening and charges the calendar year when the override is entered. The daemon picks up CLI overrides on its next bedtime check.

## Test safely

Each dry run uses temporary data, simulates activity, prints toast and lock actions, and leaves display colors unchanged. The overlay and block screen previews are real and close when `--seconds` runs out. Previews do not block any keys. Start with the virtual environment created above.

```powershell
.\.venv\Scripts\python.exe daemon.py --dry-run --at 2030-01-15T23:15:00 --seconds 3
.\.venv\Scripts\python.exe daemon.py --dry-run --at 2030-01-15T23:30:00 --seconds 3
.\.venv\Scripts\python.exe daemon.py --dry-run --at 2030-01-15T23:45:00 --seconds 35
.\.venv\Scripts\python.exe daemon.py --dry-run --at 2030-01-15T23:50:00 --seconds 65
.\.venv\Scripts\python.exe daemon.py --dry-run --at 2030-01-16T00:10:00 --seconds 15
.\.venv\Scripts\python.exe daemon.py --dry-run --at 2030-01-16T06:59:57 --seconds 6
.\.venv\Scripts\python.exe daemon.py --dry-run --capture --seconds 30
```

Use the overlay preview to test the reason and phrase without spending a real override. To verify production notifications, run the normal daemon and add a reminder due in one minute. To stop automatic enforcement, stop and disable **Remind Bedtime** in Task Scheduler. If stopping while grayscale is active, run the following in the installed folder to clear the effect:

```powershell
.\.venv\Scripts\python.exe -c "from windows import ScreenColor; ScreenColor().close()"
```

## Extend the parser

Both entry points call `parser.parse_reminder(raw_text)`. The offline path uses regex extraction and dateparser with a future-date preference. To add an optional fallback, implement `parse_with_llm` in `parser.py`. Return a dictionary with a nonempty `message`, a future local `datetime` as `due_at`, and `recurrence` as `None`, `daily`, or `weekly`. Return `None` when the fallback cannot parse a valid reminder.
