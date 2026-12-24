"""Leitner calendar: every pass schedules once; in-card retries do not.

Correct first tries advance through 1, 3, 7, 14, and 30-day intervals.
Repeating a correct answer before the due date keeps the current schedule.
Wrong first tries (including reveals) reset to box 1, due tomorrow.
A miss followed by a first-try correct return ends in box 2, due in 3 days.
Manila is UTC+08:00 with no daylight saving time.

quiz_attempts.pass_index stores the last attempted card_order position so a
resumed session can distinguish an in-card retry from a queued return.
NULL marks legacy attempts: revealed cards remain resolved even with a stored
wrong status, and their original pass does not back-fill scheduling history.
"""

from datetime import date, datetime, timedelta, timezone


MANILA = timezone(timedelta(hours=8), name="Asia/Manila")
BOX_INTERVALS = (0, 1, 3, 7, 14, 30)


def today() -> date:
    return datetime.now(MANILA).date()
