"""The play log, the welcome back and what to announce (v0.10.0). Mounted by routers/economy.py.

POST /api/play/heartbeat {visible}      -> {day, sessions, seconds, heartbeat_seconds, welcome_back}
GET  /api/play/log?days=30              -> {today, days: [...], this_week, last_week}
GET  /api/play/welcome-back             -> {show: false} | the summary of a return after 3 days away
POST /api/play/welcome-back/ack         -> {acknowledged}
GET  /api/play/announcements            -> {now, items: [{id, kind, title, text, at, until, href, notify}], settings}
GET  /api/settings/notifications        -> {free_pack, offer, streak, deal, rush}: all false at first
PUT  /api/settings/notifications {...}  -> the same, after changing the kinds named in the body

Nothing here leaves the machine: the log is a table in the player's own database.
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from ..db import get_db
from ..services import playlog, retention
from ..services.wallet import local_user

router = APIRouter(tags=["play"])


class Heartbeat(BaseModel):
    visible: bool = True  # the page is in front (document.visibilityState === "visible")


@router.post("/play/heartbeat")
def heartbeat(body: Heartbeat | None = None, db: Session = Depends(get_db)) -> dict:
    """The open page calls this every `play.heartbeat_seconds` (and when it comes to the front).
    A visit ends after `play.session_gap_minutes` without a heartbeat from a page in front."""
    return playlog.heartbeat(db, local_user(db), (body or Heartbeat()).visible)


@router.get("/play/log")
def play_log(days: int = 30, db: Session = Depends(get_db)) -> dict:
    return playlog.log(db, local_user(db), days)


@router.get("/play/welcome-back")
def welcome_back(db: Session = Depends(get_db)) -> dict:
    return playlog.welcome_back(db, local_user(db))


@router.post("/play/welcome-back/ack")
def ack_welcome_back(db: Session = Depends(get_db)) -> dict:
    return {"acknowledged": playlog.ack_welcome_back(db, local_user(db))}


@router.get("/play/announcements")
def announcements(db: Session = Depends(get_db)) -> dict:
    return retention.announcements(db, local_user(db))


class NotifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    free_pack: bool | None = None
    offer: bool | None = None
    streak: bool | None = None
    deal: bool | None = None
    rush: bool | None = None


@router.get("/settings/notifications")
def get_notifications(db: Session = Depends(get_db)) -> dict:
    """One switch per kind of system notification. All off until the player switches one on."""
    return retention.notify_settings(db)


@router.put("/settings/notifications")
def put_notifications(body: NotifyIn, db: Session = Depends(get_db)) -> dict:
    """Change the switches named in the body; the others stay as they are."""
    try:
        return retention.set_notify(db, {k: v for k, v in body.model_dump().items() if v is not None})
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
