from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import auth, models, schemas
from ..database import get_db

router = APIRouter(prefix="/api/users", tags=["Users"])


@router.get("/", response_model=List[schemas.UserResponse])
def get_users(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user),
):
    return db.query(models.User).order_by(models.User.name).all()


@router.post("/", response_model=schemas.UserResponse)
def create_user(
    body: schemas.AdminUserCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_admin),
):
    """Admin/Manager adds an employee. Only an admin can create manager/admin accounts."""
    if body.role != models.UserRole.EMPLOYEE and current_user.role != models.UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Only an admin can create manager/admin accounts")
    if db.query(models.User).filter(models.User.email == body.email).first():
        raise HTTPException(status_code=400, detail="Email already registered")
    user = models.User(
        name=body.name,
        email=body.email,
        hashed_password=auth.hash_password(body.password),
        role=body.role,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user
