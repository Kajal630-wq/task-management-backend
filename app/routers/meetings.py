"""Teams-style meetings: admin/manager schedules or starts a meeting, invitees join.

Media runs through LiveKit (an SFU), so 10+ people can be on camera at once.
Set these in .env:
    LIVEKIT_URL         wss://<your-project>.livekit.cloud   (or your self-hosted URL)
    LIVEKIT_API_KEY
    LIVEKIT_API_SECRET
"""
import os
import secrets
from datetime import datetime, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import auth, models
from ..database import get_db
from .chat import manager as ws_manager

router = APIRouter(prefix="/api/meetings", tags=["Meetings"])

LIVEKIT_URL = os.getenv("LIVEKIT_URL", "")
LIVEKIT_API_KEY = os.getenv("LIVEKIT_API_KEY", "")
LIVEKIT_API_SECRET = os.getenv("LIVEKIT_API_SECRET", "")


# ---------------- schemas ----------------
class MeetingCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: Optional[str] = None
    start_time: Optional[datetime] = None      # UTC; ignored when start_now = True
    duration_minutes: int = Field(default=30, ge=5, le=480)
    invitee_ids: List[int] = []
    start_now: bool = False


# ---------------- helpers ----------------
def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() + "Z" if dt else None


def _user(u: models.User) -> dict:
    return {"id": u.id, "name": u.name, "email": u.email, "role": u.role.value}


def _out(m: models.Meeting) -> dict:
    return {
        "id": m.id,
        "title": m.title,
        "description": m.description,
        "host": _user(m.host),
        "start_time": _iso(m.start_time),
        "duration_minutes": m.duration_minutes,
        "status": m.status,
        "started_at": _iso(m.started_at),
        "ended_at": _iso(m.ended_at),
        "invitees": [_user(i.user) for i in m.invitees],
    }


def _get_meeting(db: Session, meeting_id: int) -> models.Meeting:
    m = db.query(models.Meeting).filter(models.Meeting.id == meeting_id).first()
    if not m:
        raise HTTPException(404, "Meeting not found")
    return m


def _can_access(m: models.Meeting, user: models.User) -> bool:
    return m.host_id == user.id or any(i.user_id == user.id for i in m.invitees)


def _require_host(m: models.Meeting, user: models.User):
    if m.host_id != user.id:
        raise HTTPException(403, "Only the meeting host can do this")


def _require_livekit():
    if not (LIVEKIT_URL and LIVEKIT_API_KEY and LIVEKIT_API_SECRET):
        raise HTTPException(
            503,
            "Video service is not configured. Set LIVEKIT_URL, LIVEKIT_API_KEY and "
            "LIVEKIT_API_SECRET in the backend .env",
        )


def _lk_http_url() -> str:
    return LIVEKIT_URL.replace("wss://", "https://").replace("ws://", "http://")


async def _notify(m: models.Meeting, kind: str, exclude: Optional[int] = None):
    """Push a realtime event to every invitee (and host's other tabs) over the chat socket."""
    payload = {
        "type": kind,                       # meeting-invite | meeting-started | meeting-ended
        "meeting_id": m.id,
        "title": m.title,
        "host_name": m.host.name,
        "start_time": _iso(m.start_time),
    }
    for inv in m.invitees:
        if inv.user_id != exclude:
            await ws_manager.send_to_user(inv.user_id, payload)


# ---------------- CRUD ----------------
@router.get("/")
def list_meetings(
    db: Session = Depends(get_db), me: models.User = Depends(auth.get_current_user)
):
    """Meetings I host or am invited to, newest first."""
    invited = db.query(models.MeetingInvitee.meeting_id).filter(
        models.MeetingInvitee.user_id == me.id
    )
    rows = (
        db.query(models.Meeting)
        .filter((models.Meeting.host_id == me.id) | (models.Meeting.id.in_(invited)))
        .order_by(models.Meeting.start_time.desc())
        .limit(200)
        .all()
    )
    return [_out(m) for m in rows]


@router.post("/")
async def create_meeting(
    body: MeetingCreate,
    db: Session = Depends(get_db),
    me: models.User = Depends(auth.require_admin),
):
    now = datetime.utcnow()
    start = now if (body.start_now or not body.start_time) else body.start_time.replace(tzinfo=None)
    if not body.start_now and start < now - timedelta(minutes=5):
        raise HTTPException(400, "Meeting time is in the past")

    ids = {i for i in body.invitee_ids if i != me.id}
    if ids:
        found = {u.id for u in db.query(models.User.id).filter(models.User.id.in_(ids)).all()}
        if found != ids:
            raise HTTPException(400, "One or more invitees do not exist")

    m = models.Meeting(
        title=body.title.strip(),
        description=(body.description or "").strip() or None,
        host_id=me.id,
        start_time=start,
        duration_minutes=body.duration_minutes,
        room=f"meet-{secrets.token_urlsafe(9)}",
        status="live" if body.start_now else "scheduled",
        started_at=now if body.start_now else None,
    )
    m.invitees = [models.MeetingInvitee(user_id=uid) for uid in ids]
    db.add(m)
    db.commit()
    db.refresh(m)

    await _notify(m, "meeting-started" if body.start_now else "meeting-invite")
    return _out(m)


@router.get("/{meeting_id}")
def get_meeting(
    meeting_id: int,
    db: Session = Depends(get_db),
    me: models.User = Depends(auth.get_current_user),
):
    m = _get_meeting(db, meeting_id)
    if not _can_access(m, me):
        raise HTTPException(403, "You are not invited to this meeting")
    return _out(m)


@router.delete("/{meeting_id}")
async def cancel_meeting(
    meeting_id: int,
    db: Session = Depends(get_db),
    me: models.User = Depends(auth.get_current_user),
):
    m = _get_meeting(db, meeting_id)
    _require_host(m, me)
    if m.status == "live":
        raise HTTPException(400, "Meeting is live — end it instead")
    m.status = "cancelled"
    db.commit()
    await _notify(m, "meeting-ended")
    return {"ok": True}


# ---------------- lifecycle ----------------
@router.post("/{meeting_id}/start")
async def start_meeting(
    meeting_id: int,
    db: Session = Depends(get_db),
    me: models.User = Depends(auth.get_current_user),
):
    m = _get_meeting(db, meeting_id)
    _require_host(m, me)
    if m.status in ("ended", "cancelled"):
        raise HTTPException(400, f"Meeting is {m.status}")
    if m.status != "live":
        m.status = "live"
        m.started_at = datetime.utcnow()
        db.commit()
        await _notify(m, "meeting-started")
    return _out(m)


@router.post("/{meeting_id}/token")
def join_token(
    meeting_id: int,
    db: Session = Depends(get_db),
    me: models.User = Depends(auth.get_current_user),
):
    """Gives the caller a LiveKit access token. Invitees are held in the lobby until the host starts."""
    _require_livekit()
    from livekit import api as lk

    m = _get_meeting(db, meeting_id)
    if not _can_access(m, me):
        raise HTTPException(403, "You are not invited to this meeting")
    if m.status in ("ended", "cancelled"):
        raise HTTPException(410, f"This meeting has {m.status}")

    is_host = m.host_id == me.id
    if m.status != "live":
        if not is_host:
            raise HTTPException(409, "Waiting for the host to start the meeting")
        m.status = "live"                     # host joining == meeting starts
        m.started_at = datetime.utcnow()
        db.commit()

    grants = lk.VideoGrants(
        room_join=True,
        room=m.room,
        can_publish=True,
        can_subscribe=True,
        can_publish_data=True,
        room_admin=is_host,
    )
    jwt_token = (
        lk.AccessToken(LIVEKIT_API_KEY, LIVEKIT_API_SECRET)
        .with_identity(str(me.id))
        .with_name(me.name)
        .with_grants(grants)
        .with_ttl(timedelta(hours=8))
        .to_jwt()
    )
    return {"token": jwt_token, "url": LIVEKIT_URL, "is_host": is_host, "meeting": _out(m)}


# ---------------- host controls ----------------
async def _lk_call(fn):
    """Runs fn(lkapi) with a short-lived LiveKit server client."""
    _require_livekit()
    from livekit import api as lk

    lkapi = lk.LiveKitAPI(_lk_http_url(), LIVEKIT_API_KEY, LIVEKIT_API_SECRET)
    try:
        return await fn(lkapi, lk)
    finally:
        await lkapi.aclose()


@router.post("/{meeting_id}/end")
async def end_meeting(
    meeting_id: int,
    db: Session = Depends(get_db),
    me: models.User = Depends(auth.get_current_user),
):
    """End the meeting for everyone — every participant is disconnected."""
    m = _get_meeting(db, meeting_id)
    _require_host(m, me)
    if m.status != "ended":
        m.status = "ended"
        m.ended_at = datetime.utcnow()
        db.commit()
        try:
            await _lk_call(lambda c, lk: c.room.delete_room(lk.DeleteRoomRequest(room=m.room)))
        except HTTPException:
            raise
        except Exception:
            pass  # room may already be empty/gone
        await _notify(m, "meeting-ended")
    return _out(m)


@router.post("/{meeting_id}/mute-all")
async def mute_all(
    meeting_id: int,
    db: Session = Depends(get_db),
    me: models.User = Depends(auth.get_current_user),
):
    m = _get_meeting(db, meeting_id)
    _require_host(m, me)

    async def run(c, lk):
        res = await c.room.list_participants(lk.ListParticipantsRequest(room=m.room))
        n = 0
        for p in res.participants:
            if p.identity == str(me.id):
                continue
            for t in p.tracks:
                if t.type == lk.TrackType.AUDIO and not t.muted:
                    await c.room.mute_published_track(
                        lk.MuteRoomTrackRequest(room=m.room, identity=p.identity, track_sid=t.sid, muted=True)
                    )
                    n += 1
        return n

    return {"muted": await _lk_call(run)}


@router.post("/{meeting_id}/participants/{user_id}/mute")
async def mute_participant(
    meeting_id: int,
    user_id: int,
    db: Session = Depends(get_db),
    me: models.User = Depends(auth.get_current_user),
):
    m = _get_meeting(db, meeting_id)
    _require_host(m, me)

    async def run(c, lk):
        res = await c.room.list_participants(lk.ListParticipantsRequest(room=m.room))
        for p in res.participants:
            if p.identity == str(user_id):
                for t in p.tracks:
                    if t.type == lk.TrackType.AUDIO and not t.muted:
                        await c.room.mute_published_track(
                            lk.MuteRoomTrackRequest(room=m.room, identity=p.identity, track_sid=t.sid, muted=True)
                        )
        return True

    await _lk_call(run)
    return {"ok": True}


@router.post("/{meeting_id}/participants/{user_id}/remove")
async def remove_participant(
    meeting_id: int,
    user_id: int,
    db: Session = Depends(get_db),
    me: models.User = Depends(auth.get_current_user),
):
    m = _get_meeting(db, meeting_id)
    _require_host(m, me)
    if user_id == me.id:
        raise HTTPException(400, "You cannot remove yourself — end the meeting instead")
    await _lk_call(
        lambda c, lk: c.room.remove_participant(lk.RoomParticipantIdentity(room=m.room, identity=str(user_id)))
    )
    return {"ok": True}
