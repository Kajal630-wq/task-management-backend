import os
from datetime import date, datetime, timedelta, timezone

from dotenv import load_dotenv

load_dotenv()

# Office timezone as an offset from UTC (India = +5:30 = 330 minutes).
# A fixed offset is used so no tzdata package is needed (works on Windows too).
LOCAL_TZ = timezone(timedelta(minutes=int(os.getenv("TZ_OFFSET_MINUTES", "330"))))

# Check-in after OFFICE_START + LATE_GRACE_MINUTES is marked "late".
OFFICE_START = os.getenv("OFFICE_START", "10:00")  # HH:MM, local time
LATE_GRACE_MINUTES = int(os.getenv("LATE_GRACE_MINUTES", "15"))

# Worked less than this many hours => "half_day"
HALF_DAY_HOURS = float(os.getenv("HALF_DAY_HOURS", "4"))
# Used by the frontend progress ring
WORKDAY_HOURS = float(os.getenv("WORKDAY_HOURS", "9"))

# Weekly off days, Monday=0 ... Sunday=6.  Default: Sunday only.
WEEKLY_OFF = [int(x) for x in os.getenv("WEEKLY_OFF", "6").split(",") if x.strip() != ""]

# Yearly leave allowance per type (unpaid has no limit)
LEAVE_ALLOWANCE = {"casual": 12.0, "sick": 12.0, "earned": 15.0}
LEAVE_TYPES = ["casual", "sick", "earned", "unpaid"]


def now_utc() -> datetime:
    """Naive UTC 'now' (the rest of the app stores naive UTC datetimes)."""
    return datetime.utcnow()


def to_local(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc).astimezone(LOCAL_TZ)


def today_local() -> date:
    return datetime.now(LOCAL_TZ).date()


def office_start_minutes() -> int:
    h, m = OFFICE_START.split(":")
    return int(h) * 60 + int(m)
