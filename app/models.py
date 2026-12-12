from sqlalchemy import (
    Column, Integer, String, DateTime, Date, Float, ForeignKey, Enum, Text, UniqueConstraint,
)
from sqlalchemy.orm import relationship
from datetime import datetime
import enum
from .database import Base
from datetime import datetime
from sqlalchemy import Column, Integer, Text, Boolean, DateTime, ForeignKey

class Message(Base):
    __tablename__ = "messages"
    id = Column(Integer, primary_key=True, index=True)
    sender_id = Column(Integer, ForeignKey("users.id"), index=True, nullable=False)
    receiver_id = Column(Integer, ForeignKey("users.id"), index=True, nullable=False)
    text = Column(Text, nullable=False)
    is_read = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class TaskStatus(str, enum.Enum):
    TODO = "todo"
    IN_PROGRESS = "in_progress"
    IN_REVIEW = "in_review"
    DONE = "done"


class TaskPriority(str, enum.Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


class TaskType(str, enum.Enum):
    TASK = "task"
    BUG = "bug"
    STORY = "story"
    EPIC = "epic"


class UserRole(str, enum.Enum):
    ADMIN = "admin"
    MANAGER = "manager"
    EMPLOYEE = "employee"


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    email = Column(String(255), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    role = Column(
        Enum(UserRole, values_callable=lambda x: [e.value for e in x]),
        default=UserRole.EMPLOYEE,
        nullable=False,
    )
    created_at = Column(DateTime, default=datetime.utcnow)

    # ✅ FIX: User.tasks ko 2 alag relationships me toda
    # Pehle sirf "tasks" tha, ab "assigned_tasks" aur "reported_tasks"
    assigned_tasks = relationship(
        "Task",
        foreign_keys="Task.assignee_id",
        back_populates="assignee",
        cascade="all, delete-orphan",
    )

    reported_tasks = relationship(
        "Task",
        foreign_keys="Task.reporter_id",
        back_populates="reporter",
    )


class Task(Base):
    __tablename__ = "tasks"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)

    task_type = Column(
        Enum(TaskType, values_callable=lambda x: [e.value for e in x]),
        default=TaskType.TASK,
        nullable=False,
    )
    status = Column(
        Enum(TaskStatus, values_callable=lambda x: [e.value for e in x]),
        default=TaskStatus.TODO,
        nullable=False,
    )
    priority = Column(
        Enum(TaskPriority, values_callable=lambda x: [e.value for e in x]),
        default=TaskPriority.MEDIUM,
        nullable=False,
    )
    story_points = Column(Integer, nullable=True)
    labels = Column(String(255), nullable=True)

    start_date = Column(DateTime, nullable=True)
    due_date = Column(DateTime, nullable=True)

    assignee_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    reporter_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # ✅ FIX: foreign_keys explicitly mention
    assignee = relationship(
        "User",
        foreign_keys=[assignee_id],
        back_populates="assigned_tasks",
    )
    reporter = relationship(
        "User",
        foreign_keys=[reporter_id],
        back_populates="reported_tasks",
    )


class Attendance(Base):
    """One row per employee per day (check-in / check-out)."""

    __tablename__ = "attendance"
    __table_args__ = (UniqueConstraint("user_id", "work_date", name="uq_attendance_user_date"),)

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    work_date = Column(Date, nullable=False, index=True)  # office-local date
    check_in = Column(DateTime, nullable=False)  # naive UTC
    check_out = Column(DateTime, nullable=True)  # naive UTC
    status = Column(String(20), nullable=False, default="present")  # present | late | half_day
    note = Column(String(255), nullable=True)

    user = relationship("User")


class LeaveRequest(Base):
    __tablename__ = "leave_requests"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    leave_type = Column(String(20), nullable=False)  # casual | sick | earned | unpaid
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    days = Column(Float, nullable=False)  # working days (weekly offs excluded)
    half_day = Column(Integer, nullable=False, default=0)  # 0/1
    reason = Column(Text, nullable=True)
    status = Column(String(20), nullable=False, default="pending")  # pending|approved|rejected|cancelled
    reviewed_by_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    review_note = Column(String(255), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", foreign_keys=[user_id])
    reviewed_by = relationship("User", foreign_keys=[reviewed_by_id])


class Meeting(Base):
    """A video meeting (scheduled or instant) created by an admin/manager."""

    __tablename__ = "meetings"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    host_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    start_time = Column(DateTime, nullable=False)          # naive UTC
    duration_minutes = Column(Integer, nullable=False, default=30)
    room = Column(String(64), unique=True, index=True, nullable=False)  # LiveKit room name
    status = Column(String(20), nullable=False, default="scheduled")    # scheduled | live | ended | cancelled
    started_at = Column(DateTime, nullable=True)
    ended_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    host = relationship("User", foreign_keys=[host_id])
    invitees = relationship(
        "MeetingInvitee", back_populates="meeting", cascade="all, delete-orphan"
    )


class MeetingInvitee(Base):
    __tablename__ = "meeting_invitees"
    __table_args__ = (UniqueConstraint("meeting_id", "user_id", name="uq_meeting_invitee"),)

    id = Column(Integer, primary_key=True, index=True)
    meeting_id = Column(Integer, ForeignKey("meetings.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)

    meeting = relationship("Meeting", back_populates="invitees")
    user = relationship("User")
