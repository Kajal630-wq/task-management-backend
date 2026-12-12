from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from .. import auth, config, models, schemas, services
from ..database import get_db

router = APIRouter(prefix="/api/attendance", tags=["Attendance"])


def require_employee(user: models.User = Depends(auth.get_current_user)) -> models.User:
    if user.role != models.UserRole.EMPLOYEE:
        raise HTTPException(status_code=403, detail="Only employees mark attendance")
    return user


def _on_leave(db: Session, user_id: int, d: date) -> bool:
    return d in services.approved_leave_dates(db, user_id, d, d)


@router.get("/today", response_model=schemas.TodayResponse)
def today(db: Session = Depends(get_db), user: models.User = Depends(auth.get_current_user)):
    d = config.today_local()
    rec = (
        db.query(models.Attendance)
        .filter(models.Attendance.user_id == user.id, models.Attendance.work_date == d)
        .first()
    )
    return {
        "work_date": d,
        "server_time": config.now_utc(),
        "record": services.serialize_attendance(rec) if rec else None,
        "on_leave": _on_leave(db, user.id, d),
        "is_weekly_off": services.is_weekly_off(d),
        "workday_hours": config.WORKDAY_HOURS,
        "office_start": config.OFFICE_START,
    }


@router.post("/check-in", response_model=schemas.AttendanceResponse)
def check_in(
    body: schemas.PunchRequest = schemas.PunchRequest(),
    db: Session = Depends(get_db),
    user: models.User = Depends(require_employee),
):
    d = config.today_local()
    if (
        db.query(models.Attendance)
        .filter(models.Attendance.user_id == user.id, models.Attendance.work_date == d)
        .first()
    ):
        raise HTTPException(status_code=400, detail="You have already checked in today")
    if _on_leave(db, user.id, d):
        raise HTTPException(status_code=400, detail="You are on approved leave today")

    now = config.now_utc()
    local = config.to_local(now)
    minutes = local.hour * 60 + local.minute
    late = minutes > config.office_start_minutes() + config.LATE_GRACE_MINUTES

    rec = models.Attendance(
        user_id=user.id,
        work_date=d,
        check_in=now,
        status="late" if late else "present",
        note=body.note,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return services.serialize_attendance(rec)


@router.post("/check-out", response_model=schemas.AttendanceResponse)
def check_out(
    body: schemas.PunchRequest = schemas.PunchRequest(),
    db: Session = Depends(get_db),
    user: models.User = Depends(require_employee),
):
    d = config.today_local()
    rec = (
        db.query(models.Attendance)
        .filter(models.Attendance.user_id == user.id, models.Attendance.work_date == d)
        .first()
    )
    if not rec:
        raise HTTPException(status_code=400, detail="Check in first")
    if rec.check_out:
        raise HTTPException(status_code=400, detail="You have already checked out today")

    rec.check_out = config.now_utc()
    if services.worked_seconds(rec) < config.HALF_DAY_HOURS * 3600:
        rec.status = "half_day"
    if body.note:
        rec.note = (f"{rec.note} | " if rec.note else "") + body.note
        rec.note = rec.note[:255]
    db.commit()
    db.refresh(rec)
    return services.serialize_attendance(rec)


@router.get("/me")
def my_month(
    month: Optional[str] = Query(None, description="YYYY-MM"),
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    try:
        first = services.parse_month(month)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return services.month_report(db, user, first)


@router.get("/user/{user_id}")
def user_month(
    user_id: int,
    month: Optional[str] = Query(None, description="YYYY-MM"),
    db: Session = Depends(get_db),
    _: models.User = Depends(auth.require_admin),
):
    target = db.query(models.User).filter(models.User.id == user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    try:
        first = services.parse_month(month)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"user": schemas.UserResponse.model_validate(target), **services.month_report(db, target, first)}


@router.get("/board")
def board(
    day: Optional[date] = Query(None, alias="date"),
    db: Session = Depends(get_db),
    _: models.User = Depends(auth.require_admin),
):
    """Admin/Manager: every employee's attendance status for one day."""
    d = day or config.today_local()
    rows = services.day_status_for_all(db, d)
    counts: dict = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return {
        "date": d,
        "rows": [
            {**r, "user": schemas.UserResponse.model_validate(r["user"])} for r in rows
        ],
        "counts": counts,
    }
