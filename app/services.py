"""Shared helpers for attendance and leave logic."""
import calendar
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from . import config, models


# ---------------------------------------------------------------- attendance
def worked_seconds(a: models.Attendance) -> int:
    end = a.check_out or config.now_utc()
    return max(0, int((end - a.check_in).total_seconds()))


def serialize_attendance(a: models.Attendance, with_user: bool = False) -> dict:
    d = {
        "id": a.id,
        "user_id": a.user_id,
        "work_date": a.work_date,
        "check_in": a.check_in,
        "check_out": a.check_out,
        "status": a.status,
        "note": a.note,
        "worked_seconds": worked_seconds(a),
    }
    if with_user:
        d["user"] = a.user
    return d


def is_weekly_off(d: date) -> bool:
    return d.weekday() in config.WEEKLY_OFF


def count_leave_days(start: date, end: date, half_day: bool) -> float:
    if half_day:
        return 0.5 if not is_weekly_off(start) else 0
    n = 0
    d = start
    while d <= end:
        if not is_weekly_off(d):
            n += 1
        d += timedelta(days=1)
    return float(n)


def approved_leave_dates(db: Session, user_id: int, start: date, end: date) -> set:
    """All dates in [start, end] on which the user has an approved leave."""
    rows = (
        db.query(models.LeaveRequest)
        .filter(
            models.LeaveRequest.user_id == user_id,
            models.LeaveRequest.status == "approved",
            models.LeaveRequest.start_date <= end,
            models.LeaveRequest.end_date >= start,
        )
        .all()
    )
    out = set()
    for r in rows:
        d = max(r.start_date, start)
        while d <= min(r.end_date, end):
            out.add(d)
            d += timedelta(days=1)
    return out


def parse_month(month: Optional[str]) -> date:
    if not month:
        t = config.today_local()
        return date(t.year, t.month, 1)
    try:
        y, m = month.split("-")
        return date(int(y), int(m), 1)
    except Exception:
        raise ValueError("month must be YYYY-MM")


def month_report(db: Session, user: models.User, first: date) -> dict:
    last_day = calendar.monthrange(first.year, first.month)[1]
    last = date(first.year, first.month, last_day)
    today = config.today_local()

    recs = (
        db.query(models.Attendance)
        .filter(
            models.Attendance.user_id == user.id,
            models.Attendance.work_date >= first,
            models.Attendance.work_date <= last,
        )
        .all()
    )
    by_date: Dict[date, models.Attendance] = {r.work_date: r for r in recs}
    leave_dates = approved_leave_dates(db, user.id, first, last)
    joined = user.created_at.date() if user.created_at else first

    days: List[dict] = []
    summary = {"present": 0, "late": 0, "half_day": 0, "leave": 0, "absent": 0, "total_seconds": 0}
    for i in range(last_day):
        d = first + timedelta(days=i)
        rec = by_date.get(d)
        if rec:
            status = rec.status
            summary[status] = summary.get(status, 0) + 1
            summary["total_seconds"] += worked_seconds(rec)
        elif d in leave_dates:
            status = "leave"
            summary["leave"] += 1
        elif is_weekly_off(d):
            status = "weekly_off"
        elif d > today:
            status = "upcoming"
        elif d < joined:
            status = "none"
        elif d == today:
            status = "not_marked"
        else:
            status = "absent"
            summary["absent"] += 1
        days.append(
            {
                "date": d,
                "status": status,
                "check_in": rec.check_in if rec else None,
                "check_out": rec.check_out if rec else None,
                "worked_seconds": worked_seconds(rec) if rec else 0,
            }
        )
    return {"month": f"{first.year:04d}-{first.month:02d}", "days": days, "summary": summary}


# -------------------------------------------------------------------- leaves
def leave_balance(db: Session, user_id: int, year: Optional[int] = None) -> List[dict]:
    year = year or config.today_local().year
    jan1, dec31 = date(year, 1, 1), date(year, 12, 31)
    rows = (
        db.query(models.LeaveRequest)
        .filter(
            models.LeaveRequest.user_id == user_id,
            models.LeaveRequest.status.in_(["approved", "pending"]),
            models.LeaveRequest.start_date >= jan1,
            models.LeaveRequest.start_date <= dec31,
        )
        .all()
    )
    out = []
    for t in config.LEAVE_TYPES:
        used = sum(r.days for r in rows if r.leave_type == t and r.status == "approved")
        pending = sum(r.days for r in rows if r.leave_type == t and r.status == "pending")
        total = config.LEAVE_ALLOWANCE.get(t)  # None => unlimited
        out.append(
            {
                "leave_type": t,
                "total": total,
                "used": used,
                "pending": pending,
                "remaining": None if total is None else max(0.0, total - used - pending),
            }
        )
    return out


def has_overlap(db: Session, user_id: int, start: date, end: date, exclude_id: Optional[int] = None) -> bool:
    q = db.query(models.LeaveRequest).filter(
        models.LeaveRequest.user_id == user_id,
        models.LeaveRequest.status.in_(["pending", "approved"]),
        models.LeaveRequest.start_date <= end,
        models.LeaveRequest.end_date >= start,
    )
    if exclude_id:
        q = q.filter(models.LeaveRequest.id != exclude_id)
    return db.query(q.exists()).scalar()


def day_status_for_all(db: Session, d: date) -> List[dict]:
    """Attendance board for one date: every employee with their status."""
    employees = (
        db.query(models.User)
        .filter(models.User.role == models.UserRole.EMPLOYEE)
        .order_by(models.User.name)
        .all()
    )
    recs = {
        r.user_id: r
        for r in db.query(models.Attendance).filter(models.Attendance.work_date == d).all()
    }
    leave_user_ids = {
        r.user_id
        for r in db.query(models.LeaveRequest).filter(
            models.LeaveRequest.status == "approved",
            models.LeaveRequest.start_date <= d,
            models.LeaveRequest.end_date >= d,
        )
    }
    today = config.today_local()
    rows = []
    for u in employees:
        rec = recs.get(u.id)
        if rec:
            status = rec.status
        elif u.id in leave_user_ids:
            status = "leave"
        elif is_weekly_off(d):
            status = "weekly_off"
        elif d > today:
            status = "upcoming"
        elif u.created_at and d < u.created_at.date():
            status = "none"
        elif d == today:
            status = "not_marked"
        else:
            status = "absent"
        rows.append(
            {
                "user": u,
                "status": status,
                "check_in": rec.check_in if rec else None,
                "check_out": rec.check_out if rec else None,
                "worked_seconds": worked_seconds(rec) if rec else 0,
            }
        )
    return rows
