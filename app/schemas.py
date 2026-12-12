from pydantic import BaseModel, EmailStr
from datetime import datetime
from typing import Optional, List
from .models import TaskStatus, TaskPriority, TaskType, UserRole


# ============ USER SCHEMAS ============
class UserCreate(BaseModel):
    name: str
    email: EmailStr
    password: str
    role: UserRole = UserRole.EMPLOYEE


class UserResponse(BaseModel):
    id: int
    name: str
    email: str
    role: UserRole

    class Config:
        from_attributes = True


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class Token(BaseModel):
    access_token: str
    token_type: str
    user: UserResponse


# ============ TASK SCHEMAS ============
class TaskCreate(BaseModel):
    title: str
    description: Optional[str] = None
    task_type: TaskType = TaskType.TASK
    priority: TaskPriority = TaskPriority.MEDIUM
    status: TaskStatus = TaskStatus.TODO
    story_points: Optional[int] = None
    labels: Optional[str] = None
    start_date: Optional[datetime] = None
    due_date: Optional[datetime] = None
    assignee_id: Optional[int] = None


class TaskUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    task_type: Optional[TaskType] = None
    status: Optional[TaskStatus] = None
    priority: Optional[TaskPriority] = None
    story_points: Optional[int] = None
    labels: Optional[str] = None
    start_date: Optional[datetime] = None
    due_date: Optional[datetime] = None
    assignee_id: Optional[int] = None


class TaskResponse(BaseModel):
    id: int
    title: str
    description: Optional[str]
    task_type: TaskType
    status: TaskStatus
    priority: TaskPriority
    story_points: Optional[int]
    labels: Optional[str]
    start_date: Optional[datetime]
    due_date: Optional[datetime]
    assignee_id: Optional[int]
    reporter_id: Optional[int]
    created_at: datetime
    updated_at: Optional[datetime]
    assignee: Optional[UserResponse]
    reporter: Optional[UserResponse]

    class Config:
        from_attributes = True

# ============ SHARED ============
from datetime import date as _date  # noqa: E402
from typing import Annotated, Literal  # noqa: E402
from pydantic import PlainSerializer, Field  # noqa: E402


def _as_utc_iso(v: datetime) -> str:
    # Stored as naive UTC; add "Z" so browsers convert to the viewer's local time.
    return v.isoformat() + "Z" if v.tzinfo is None else v.isoformat()


UtcDateTime = Annotated[datetime, PlainSerializer(_as_utc_iso, return_type=str)]


# ============ ATTENDANCE SCHEMAS ============
class PunchRequest(BaseModel):
    note: Optional[str] = Field(default=None, max_length=255)


class AttendanceResponse(BaseModel):
    id: int
    user_id: int
    work_date: _date
    check_in: UtcDateTime
    check_out: Optional[UtcDateTime] = None
    status: str
    note: Optional[str] = None
    worked_seconds: int
    user: Optional[UserResponse] = None


class TodayResponse(BaseModel):
    work_date: _date
    server_time: UtcDateTime
    record: Optional[AttendanceResponse] = None
    on_leave: bool = False
    is_weekly_off: bool = False
    workday_hours: float
    office_start: str


# ============ LEAVE SCHEMAS ============
LeaveTypeLiteral = Literal["casual", "sick", "earned", "unpaid"]


class LeaveCreate(BaseModel):
    leave_type: LeaveTypeLiteral
    start_date: _date
    end_date: _date
    half_day: bool = False
    reason: Optional[str] = Field(default=None, max_length=1000)


class LeaveReview(BaseModel):
    action: Literal["approve", "reject"]
    note: Optional[str] = Field(default=None, max_length=255)


class LeaveResponse(BaseModel):
    id: int
    user_id: int
    leave_type: str
    start_date: _date
    end_date: _date
    days: float
    half_day: bool
    reason: Optional[str] = None
    status: str
    review_note: Optional[str] = None
    reviewed_at: Optional[UtcDateTime] = None
    created_at: Optional[UtcDateTime] = None
    user: Optional[UserResponse] = None
    reviewed_by: Optional[UserResponse] = None

    class Config:
        from_attributes = True


class AdminUserCreate(BaseModel):
    name: str
    email: EmailStr
    password: str = Field(min_length=6)
    role: UserRole = UserRole.EMPLOYEE
