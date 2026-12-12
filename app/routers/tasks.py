from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List, Optional
from .. import models, schemas, auth
from ..database import get_db
from ..models import TaskStatus

router = APIRouter(prefix="/api/tasks", tags=["Tasks"])


@router.get("/", response_model=List[schemas.TaskResponse])
def get_tasks(
    status: Optional[TaskStatus] = None,
    assignee_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user)
):
    """
    Admin/Manager: saare tasks dikhte hain
    Employee: apne assigned tasks + apne banaye tasks dikhte hain
    """
    query = db.query(models.Task)

    if current_user.role == models.UserRole.EMPLOYEE:
        # Employee ko sirf apne tasks (assigned ya reported)
        query = query.filter(
            (models.Task.assignee_id == current_user.id) |
            (models.Task.reporter_id == current_user.id)
        )

    if status:
        query = query.filter(models.Task.status == status)
    if assignee_id:
        query = query.filter(models.Task.assignee_id == assignee_id)

    return query.order_by(models.Task.created_at.desc()).all()


@router.post("/", response_model=schemas.TaskResponse)
def create_task(
    task: schemas.TaskCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user)
):
    """
    Ab Employee bhi task create kar sakta hai!
    Employee sirf khud ko assign kar sakta hai.
    Admin/Manager kisi ko bhi assign kar sakte hain.
    """
    task_data = task.model_dump()

    # Employee restrictions
    if current_user.role == models.UserRole.EMPLOYEE:
        # Employee sirf khud ko assign kar sakta hai
        task_data["assignee_id"] = current_user.id

    # Reporter always current user
    task_data["reporter_id"] = current_user.id

    new_task = models.Task(**task_data)
    db.add(new_task)
    db.commit()
    db.refresh(new_task)
    return new_task


@router.patch("/{task_id}", response_model=schemas.TaskResponse)
def update_task(
    task_id: int,
    task_update: schemas.TaskUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user)
):
    task = db.query(models.Task).filter(models.Task.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    update_data = task_update.model_dump(exclude_unset=True)

    # Employee restrictions
    if current_user.role == models.UserRole.EMPLOYEE:
        # Employee sirf apne task update kar sakta hai
        if task.assignee_id != current_user.id and task.reporter_id != current_user.id:
            raise HTTPException(status_code=403, detail="Not authorized")

        # Employee sirf status aur description change kar sakta hai
        allowed = {"status", "description"}
        update_data = {k: v for k, v in update_data.items() if k in allowed}

    for key, value in update_data.items():
        setattr(task, key, value)

    db.commit()
    db.refresh(task)
    return task


@router.delete("/{task_id}")
def delete_task(
    task_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user)
):
    task = db.query(models.Task).filter(models.Task.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    # Employee apne tasks delete kar sakta hai, Admin sab
    if current_user.role == models.UserRole.EMPLOYEE:
        if task.reporter_id != current_user.id:
            raise HTTPException(status_code=403, detail="Not authorized")

    db.delete(task)
    db.commit()
    return {"message": "Task deleted"}