from typing import Dict, List
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query, Depends
from jose import JWTError, jwt
from sqlalchemy import func, or_, and_
from sqlalchemy.orm import Session
from .. import auth, models
from ..database import SessionLocal, get_db   # get_db tumhare project me jo naam ho

router = APIRouter()

SIGNAL_TYPES = {"call-offer", "call-answer", "call-ice", "call-end", "call-reject"}


class ConnectionManager:
    def __init__(self):
        self.users: Dict[int, List[WebSocket]] = {}   # user_id -> uske sockets (multiple tabs)

    async def connect(self, ws: WebSocket, user_id: int):
        await ws.accept()
        self.users.setdefault(user_id, []).append(ws)

    def disconnect(self, ws: WebSocket, user_id: int):
        conns = self.users.get(user_id, [])
        if ws in conns:
            conns.remove(ws)
        if not conns:
            self.users.pop(user_id, None)

    async def send_to_user(self, user_id: int, payload: dict):
        for ws in list(self.users.get(user_id, [])):
            try:
                await ws.send_json(payload)
            except Exception:
                pass


manager = ConnectionManager()


def verify_token(token: str, db: Session) -> models.User:
    payload = jwt.decode(token, auth.SECRET_KEY, algorithms=[auth.ALGORITHM])
    user_id = payload.get("sub")
    if user_id is None:
        raise ValueError("No user id")
    user = db.query(models.User).filter(models.User.id == int(user_id)).first()
    if not user:
        raise ValueError("User not found")
    return user


@router.websocket("/ws/chat")
async def chat_socket(websocket: WebSocket, token: str = Query(...)):
    db = SessionLocal()
    try:
        user = verify_token(token, db)
    except (JWTError, ValueError):
        db.close()
        await websocket.close(code=1008)
        return

    await manager.connect(websocket, user.id)
    try:
        while True:
            data = await websocket.receive_json()
            try:
                to = int(data.get("to"))
            except (TypeError, ValueError):
                continue

            # voice call signals: DB me save nahi, bas doosre user ko forward
            if data.get("type") in SIGNAL_TYPES:
                await manager.send_to_user(to, {
                    "type": data["type"],
                    "from": user.id,
                    "from_name": user.name,
                    "data": data.get("data"),
                })
                continue

            # normal text message
            text = str(data.get("text", "")).strip()
            if not text or to == user.id:
                continue
            if not db.query(models.User).filter(models.User.id == to).first():
                continue

            msg = models.Message(sender_id=user.id, receiver_id=to, text=text)
            db.add(msg)
            db.commit()
            db.refresh(msg)

            payload = {
                "id": msg.id,
                "from": user.id,
                "from_name": user.name,
                "to": to,
                "text": msg.text,
                "created_at": msg.created_at.isoformat() + "Z",
            }
            await manager.send_to_user(to, payload)        # receiver (kisi bhi page pe ho)
            await manager.send_to_user(user.id, payload)   # sender ke saare tabs
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(websocket, user.id)
        db.close()


# ---------- REST: history + unread ----------

@router.get("/api/messages/unread")
def unread_counts(db: Session = Depends(get_db), me: models.User = Depends(auth.get_current_user)):
    rows = (
        db.query(models.Message.sender_id, func.count(models.Message.id))
        .filter(models.Message.receiver_id == me.id, models.Message.is_read == False)  # noqa: E712
        .group_by(models.Message.sender_id)
        .all()
    )
    return {str(sender): count for sender, count in rows}


@router.get("/api/messages/{other_id}")
def history(other_id: int, db: Session = Depends(get_db), me: models.User = Depends(auth.get_current_user)):
    msgs = (
        db.query(models.Message)
        .filter(or_(
            and_(models.Message.sender_id == me.id, models.Message.receiver_id == other_id),
            and_(models.Message.sender_id == other_id, models.Message.receiver_id == me.id),
        ))
        .order_by(models.Message.id.desc())
        .limit(200)
        .all()
    )
    msgs.reverse()
    return [
        {"id": m.id, "from": m.sender_id, "to": m.receiver_id, "text": m.text,
         "created_at": m.created_at.isoformat() + "Z"}
        for m in msgs
    ]


@router.post("/api/messages/{other_id}/read")
def mark_read(other_id: int, db: Session = Depends(get_db), me: models.User = Depends(auth.get_current_user)):
    db.query(models.Message).filter(
        models.Message.sender_id == other_id,
        models.Message.receiver_id == me.id,
        models.Message.is_read == False,  # noqa: E712
    ).update({"is_read": True})
    db.commit()
    return {"ok": True}