from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import auth, config, models, schemas, services
from ..database import get_db

router = APIRouter(prefix="/api/admin", tags=["Admin"])


@router.get("/summary")
def summary(db: Session = Depends(get_db), _: models.User = Depends(auth.require_admin)):
    today = config.today_local()
    rows = services.day_status_for_all(db, today)
    counts: dict = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1

    task_counts = {s.value: 0 for s in models.TaskStatus}
    for st, n in db.query(models.Task.status, func.count(models.Task.id)).group_by(models.Task.status):
        task_counts[st.value if hasattr(st, "value") else st] = n

    now = config.now_utc()
    overdue = (
        db.query(func.count(models.Task.id))
        .filter(models.Task.due_date.isnot(None), models.Task.due_date < now, models.Task.status != models.TaskStatus.DONE)
        .scalar()
    )
    pending_leaves = (
        db.query(func.count(models.LeaveRequest.id))
        .filter(models.LeaveRequest.status == "pending")
        .scalar()
    )
    return {
        "date": today,
        "total_employees": len(rows),
        "present": counts.get("present", 0) + counts.get("half_day", 0),
        "late": counts.get("late", 0),
        "on_leave": counts.get("leave", 0),
        "not_marked": counts.get("not_marked", 0) + counts.get("absent", 0),
        "is_weekly_off": services.is_weekly_off(today),
        "pending_leaves": pending_leaves,
        "overdue_tasks": overdue,
        "tasks": task_counts,
    }


@router.get("/employees")
def employees(db: Session = Depends(get_db), _: models.User = Depends(auth.require_admin)):
    """Every employee with today's attendance and workload."""
    today = config.today_local()
    board = {r["user"].id: r for r in services.day_status_for_all(db, today)}
    users = db.query(models.User).order_by(models.User.name).all()
    now = config.now_utc()

    out = []
    for u in users:
        tasks = db.query(models.Task).filter(models.Task.assignee_id == u.id).all()
        open_tasks = [t for t in tasks if t.status != models.TaskStatus.DONE]
        pending = (
            db.query(func.count(models.LeaveRequest.id))
            .filter(models.LeaveRequest.user_id == u.id, models.LeaveRequest.status == "pending")
            .scalar()
        )
        b = board.get(u.id)
        out.append(
            {
                "user": schemas.UserResponse.model_validate(u),
                "joined": u.created_at,
                "today_status": b["status"] if b else None,
                "check_in": b["check_in"] if b else None,
                "check_out": b["check_out"] if b else None,
                "open_tasks": len(open_tasks),
                "done_tasks": len(tasks) - len(open_tasks),
                "overdue_tasks": sum(1 for t in open_tasks if t.due_date and t.due_date < now),
                "pending_leaves": pending,
            }
        )
    return out
