"""The one place the application reads the clock.

The domain never calls this: a date such as "today" is passed in. Only the
CLI and the API call it, so every date the system acts on is traceable to a
caller.
"""

from datetime import date, datetime
from zoneinfo import ZoneInfo

INDIA = ZoneInfo("Asia/Kolkata")


def today_in_india(now: datetime | None = None) -> date:
    """Today's date in India. `now` is for tests; it must be timezone-aware."""
    return (now or datetime.now(INDIA)).astimezone(INDIA).date()
