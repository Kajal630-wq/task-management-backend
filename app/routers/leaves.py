from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import auth, config, models, schemas, services
from ..database import get_db

router = APIRouter(prefix="/api/leaves", tags=["Leaves"])


def _is_management(user: models.User) -> bool:
    return user.role in (models.UserRole.ADMIN, models.UserRole.MANAGER)


@router.get("/balance")
def my_balance(
    user_id: Optional[int] = None,
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    target_id = user.id
    if user_id and user_id != user.id:
        if not _is_management(user):
            raise HTTPException(status_code=403, detail="Not authorized")
        target_id = user_id
    return services.leave_balance(db, target_id)


@router.get("/", response_model=List[schemas.LeaveResponse])
def list_leaves(
    status: Optional[str] = None,
    user_id: Optional[int] = None,
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    """Employee: own requests. Admin/Manager: everyone's."""
    q = db.query(models.LeaveRequest)
    if not _is_management(user):
        q = q.filter(models.LeaveRequest.user_id == user.id)
    elif user_id:
        q = q.filter(models.LeaveRequest.user_id == user_id)
    if status:
        q = q.filter(models.LeaveRequest.status == status)
    return q.order_by(models.LeaveRequest.created_at.desc()).all()


@router.post("/", response_model=schemas.LeaveResponse)
def apply_leave(
    body: schemas.LeaveCreate,
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    if user.role != models.UserRole.EMPLOYEE:
        raise HTTPException(status_code=403, detail="Only employees apply for leave")
    if body.end_date < body.start_date:
        raise HTTPException(status_code=400, detail="End date cannot be before start date")
    if body.half_day and body.start_date != body.end_date:
        raise HTTPException(status_code=400, detail="Half day leave must be a single day")

    days = services.count_leave_days(body.start_date, body.end_date, body.half_day)
    if days <= 0:
        raise HTTPException(status_code=400, detail="Selected dates are all weekly offs")
    if services.has_overlap(db, user.id, body.start_date, body.end_date):
        raise HTTPException(
            status_code=400, detail="You already have a leave request on these dates"
        )

    if body.leave_type != "unpaid":
        bal = next(
            b
            for b in services.leave_balance(db, user.id, body.start_date.year)
            if b["leave_type"] == body.leave_type
        )
        if days > bal["remaining"]:
            raise HTTPException(
                status_code=400,
                detail=f"Not enough {body.leave_type} leave. {bal['remaining']:g} day(s) left, requested {days:g}",
            )

    leave = models.LeaveRequest(
        user_id=user.id,
        leave_type=body.leave_type,
        start_date=body.start_date,
        end_date=body.end_date,
        days=days,
        half_day=1 if body.half_day else 0,
        reason=body.reason,
        status="pending",
    )
    db.add(leave)
    db.commit()
    db.refresh(leave)
    return leave


@router.patch("/{leave_id}/cancel", response_model=schemas.LeaveResponse)
def cancel_leave(
    leave_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    leave = db.query(models.LeaveRequest).filter(models.LeaveRequest.id == leave_id).first()
    if not leave:
        raise HTTPException(status_code=404, detail="Leave request not found")
    if leave.user_id != user.id:
        raise HTTPException(status_code=403, detail="Not authorized")
    can_cancel = leave.status == "pending" or (
        leave.status == "approved" and leave.start_date > config.today_local()
    )
    if not can_cancel:
        raise HTTPException(status_code=400, detail="This leave can no longer be cancelled")
    leave.status = "cancelled"
    db.commit()
    db.refresh(leave)
    return leave


@router.patch("/{leave_id}/review", response_model=schemas.LeaveResponse)
def review_leave(
    leave_id: int,
    body: schemas.LeaveReview,
    db: Session = Depends(get_db),
    reviewer: models.User = Depends(auth.require_admin),
):
    leave = db.query(models.LeaveRequest).filter(models.LeaveRequest.id == leave_id).first()
    if not leave:
        raise HTTPException(status_code=404, detail="Leave request not found")
    if leave.status != "pending":
        raise HTTPException(status_code=400, detail=f"Request is already {leave.status}")

    if body.action == "approve":
        if leave.leave_type != "unpaid":
            bal = next(
                b
                for b in services.leave_balance(db, leave.user_id, leave.start_date.year)
                if b["leave_type"] == leave.leave_type
            )
            # only already-approved leave counts against the allowance here
            if bal["used"] + leave.days > bal["total"]:
                raise HTTPException(status_code=400, detail="Employee has insufficient leave balance")
        leave.status = "approved"
    else:
        leave.status = "rejected"

    leave.reviewed_by_id = reviewer.id
    leave.review_note = body.note
    leave.reviewed_at = config.now_utc()
    db.commit()
    db.refresh(leave)
    return leave
