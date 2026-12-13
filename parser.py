"""Offline natural-language capture. Dates are interpreted in local wall time."""
import re
from datetime import datetime, timedelta

import dateparser

CLOCK = r"(?:\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)|\d{1,2}:\d{2}|noon|midnight)"
DAY = (r"(?:today|tomorrow|tonight|(?:next\s+)?(?:monday|tuesday|wednesday|thursday|"
       r"friday|saturday|sunday)|next\s+(?:week|month|year)|"
       r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}(?:/\d{2,4})?|"
       r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
       r"aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
       r"\s+\d{1,2}(?:,?\s+\d{4})?)")
TIME_SUFFIX = re.compile(
    rf"(?:^|\s+)(?:(?:on\s+)?{DAY}(?:(?:\s+at\s+|\s+){CLOCK})?|"
    rf"in\s+\d+\s+(?:minutes?|hours?|days?|weeks?)|(?:at\s+)?{CLOCK})$",
    re.IGNORECASE,
)
REPEAT = re.compile(r"\s+(?:(daily|weekly)|every\s+(day|week))(?=\s|$)", re.IGNORECASE)


def parse_with_llm(raw_text: str) -> dict | None:
    """Optional extension point. Return message, a local datetime, and recurrence."""
    return None


def parse_reminder(raw_text: str) -> dict:
    text = raw_text.strip()
    now = datetime.now()
    recurrence = None
    repeats = list(REPEAT.finditer(text))
    for repeat in reversed(repeats):
        tail = text[repeat.end():].strip()
        if not tail or TIME_SUFFIX.fullmatch(tail):
            recurrence = "daily" if (repeat[1] or repeat[2]).lower() in {"daily", "day"} else "weekly"
            text = (text[:repeat.start()] + text[repeat.end():]).strip()
            break

    match = TIME_SUFFIX.search(text)
    if match:
        message = text[:match.start()].rstrip(" ,:-")
        expression = match[0].strip()
        expression = re.sub(r"^on\s+", "", expression, flags=re.I)
        # Give date-only reminders a predictable local time.
        if re.fullmatch(DAY, expression, re.I):
            expression += " at 21:00" if expression.lower() == "tonight" else " at 09:00"
        expression = re.sub(r"\btonight\b", "today", expression, flags=re.I)
        expression = re.sub(r"\bnoon\b", "12:00", expression, flags=re.I)
        expression = re.sub(r"\bmidnight\b", "00:00", expression, flags=re.I)
        due = dateparser.parse(expression, languages=["en"], settings={
            "PREFER_DATES_FROM": "future", "RELATIVE_BASE": now,
        })
        if message and due and due > now:
            return dict(message=message, due_at=due, recurrence=recurrence)

    fallback = parse_with_llm(raw_text)
    if fallback:
        return fallback
    raise ValueError('Enter a task and a future time, such as "Submit report tomorrow at 4pm".')


def format_due(due):
    today = datetime.now().date()
    label = {today: "Today", today + timedelta(days=1): "Tomorrow"}.get(due.date())
    return f"{label or due.strftime('%Y-%m-%d')} {due.strftime('%I:%M %p').lstrip('0')}"
