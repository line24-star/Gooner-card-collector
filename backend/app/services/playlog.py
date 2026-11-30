"""The play log and the welcome back (v0.10.0).

The log is one row per local day (models.PlayDay): visits, time with the page in front, packs
opened by where they came from, tags added, the check-in, the first and the last action. The
server writes it from the requests it gets anyway (`note`) and from the open page's heartbeat
(`heartbeat`). It answers the questions the plan could only guess at ("how many visits a day?").
It never leaves the player's database, and a game reset clears it.

The welcome back: when the page comes to the front after `play.away_days` days or more, a summary
of what happened meanwhile is due once. It stays due until the page says it was shown (`ack`).
"""

import json
import time
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..game import market as mk
from ..game import retention as rt
from ..game.config import get_config
from ..models import AppState, MediaItem, PlayDay, User

SOURCES = ("bought", "free", "reward")


def _front_key(user: User) -> str:
    return f"play_last:{user.id}"


def _welcome_key(user: User) -> str:
    return f"welcome_back:{user.id}"


def _json(db: Session, key: str):
    row = db.get(AppState, key)
    if row is None or not row.value:
        return None
    try:
        return json.loads(row.value)
    except ValueError:
        return None


def last_front(db: Session, user: User) -> float | None:
    """When the page was last in front (a visible heartbeat or an action), in epoch seconds."""
    state = _json(db, _front_key(user))
    try:
        return float(state["front"]) if isinstance(state, dict) and state.get("front") is not None else None
    except (TypeError, ValueError):
        return None


def _row(db: Session, user: User, day: date) -> PlayDay:
    row = db.scalar(select(PlayDay).where(PlayDay.user_id == user.id, PlayDay.day == day.isoformat()))
    if row is None:
        row = PlayDay(user_id=user.id, day=day.isoformat(), sessions=0, seconds=0.0, packs_bought=0, packs_free=0,
                      packs_reward=0, tags_added=0, checked_in=False)
        try:
            with db.begin_nested():  # a heartbeat and an action can meet on a new day: one of them makes the row
                db.add(row)
                db.flush()
        except IntegrityError:
            row = db.scalar(select(PlayDay).where(PlayDay.user_id == user.id, PlayDay.day == day.isoformat()))
    return row


def _front(db: Session, user: User, now: float, day: date | None = None) -> PlayDay:
    """The page is in front at `now`: count the visit and the time, note a return after a long
    absence, and hand back the day's row. Flushes; the caller commits."""
    cfg = get_config()
    last = last_front(db, user)
    beat = rt.heartbeat(last, now, cfg.play.session_gap_minutes * 60, cfg.play.heartbeat_seconds * 2)
    if rt.welcome_back_due(cfg, last, now):
        db.merge(AppState(key=_welcome_key(user), value=json.dumps({"since": last, "at": now})))
    row = _row(db, user, day or datetime.fromtimestamp(now).date())
    if beat.new_session or not row.sessions:
        row.sessions = (row.sessions or 0) + 1  # a visit that runs past midnight counts for the new day too
    row.seconds = (row.seconds or 0.0) + beat.seconds
    if last is None or now >= last:  # a clock set back does not move "last seen" back
        db.merge(AppState(key=_front_key(user), value=json.dumps({"front": now})))
    db.flush()
    return row


def note(db: Session, user: User, *, pack_source: str | None = None, tags: int = 0, checked_in: bool = False,
         now: float | None = None, day: date | None = None) -> None:
    """Something the player did: a pack opened (`pack_source` = the pack's source), tags added, the
    check-in. Counted for the local day of `now` (or `day`). The caller commits."""
    now = time.time() if now is None else now
    row = _front(db, user, now, day)
    at = datetime.fromtimestamp(now, tz=timezone.utc)
    if row.first_action_at is None:
        row.first_action_at = at
    row.last_action_at = at
    if pack_source is not None:
        kind = pack_source if pack_source in ("bought", "free") else "reward"
        setattr(row, f"packs_{kind}", (getattr(row, f"packs_{kind}") or 0) + 1)
    if tags > 0:
        row.tags_added = (row.tags_added or 0) + tags
    if checked_in:
        row.checked_in = True
    db.flush()


def heartbeat(db: Session, user: User, visible: bool, now: float | None = None) -> dict:
    """The open page's sign of life (POST /api/play/heartbeat). Only a page that is in front counts:
    a hidden one changes nothing. Commits."""
    cfg = get_config()
    now = time.time() if now is None else now
    today = datetime.fromtimestamp(now).date()
    if visible:
        row = _front(db, user, now)
        db.commit()
    else:
        row = db.scalar(select(PlayDay).where(PlayDay.user_id == user.id, PlayDay.day == today.isoformat()))
    return {
        "day": today.isoformat(),
        "sessions": row.sessions if row else 0,
        "seconds": round(row.seconds) if row else 0,
        "heartbeat_seconds": cfg.play.heartbeat_seconds,
        "welcome_back": _json(db, _welcome_key(user)) is not None,
    }


# ---------------------------------------------------------------- reading it


def _day_out(day: date, row: PlayDay | None) -> dict:
    def iso(d: datetime | None) -> str | None:
        if d is None:
            return None
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).isoformat()

    b, f, r = ((row.packs_bought or 0), (row.packs_free or 0), (row.packs_reward or 0)) if row else (0, 0, 0)
    seconds = round(row.seconds or 0) if row else 0
    return {
        "day": day.isoformat(),
        "played": row is not None,
        "sessions": (row.sessions or 0) if row else 0,
        "seconds": seconds,
        "minutes": round(seconds / 60),
        "packs": {"bought": b, "free": f, "reward": r, "total": b + f + r},
        "tags": (row.tags_added or 0) if row else 0,
        "checked_in": bool(row.checked_in) if row else False,
        "first_action_at": iso(row.first_action_at) if row else None,
        "last_action_at": iso(row.last_action_at) if row else None,
    }


def _summary(days: list[dict], start: date, end: date) -> dict:
    played = [d for d in days if d["played"]]
    seconds = sum(d["seconds"] for d in played)
    packs = {k: sum(d["packs"][k] for d in played) for k in ("bought", "free", "reward", "total")}
    return {
        "from": start.isoformat(), "to": end.isoformat(),
        "days_played": len(played), "sessions": sum(d["sessions"] for d in played),
        "seconds": seconds, "minutes": round(seconds / 60),
        "packs": packs, "tags": sum(d["tags"] for d in played),
        "checkins": sum(1 for d in played if d["checked_in"]),
    }


def log(db: Session, user: User, days: int = 30, today: date | None = None) -> dict:
    """GET /api/play/log: the last `days` local days (1 to 366), oldest first, a day without a row
    with zeros and `played` false; and a summary of this week and of last week (Monday to Sunday,
    the weeks of the weekly goals), whatever `days` is."""
    today = today or date.today()
    days = max(1, min(int(days), 366))
    monday = today - timedelta(days=today.weekday())
    first = min(today - timedelta(days=days - 1), monday - timedelta(days=7))
    rows = {r.day: r for r in db.scalars(
        select(PlayDay).where(PlayDay.user_id == user.id, PlayDay.day >= first.isoformat(), PlayDay.day <= today.isoformat()))}

    def span(a: date, b: date) -> list[dict]:
        return [_day_out(a + timedelta(days=i), rows.get((a + timedelta(days=i)).isoformat())) for i in range((b - a).days + 1)]

    return {
        "today": today.isoformat(),
        "days": span(today - timedelta(days=days - 1), today),
        "this_week": _summary(span(monday, today), monday, monday + timedelta(days=6)),
        "last_week": _summary(span(monday - timedelta(days=7), monday - timedelta(days=1)),
                              monday - timedelta(days=7), monday - timedelta(days=1)),
    }


# ---------------------------------------------------------------- welcome back


def welcome_back(db: Session, user: User, now: float | None = None, today: date | None = None) -> dict:
    """GET /api/play/welcome-back: `{show: false}`, or the summary of a return after
    `play.away_days` days or more. It is due from the first sign of the return (this request or a
    heartbeat) until `ack`, so a reload shows the same one and the next page load after `ack` none.

    The summary: `since` (when the page was last in front) and `away_days`; the collection's value
    then and now (`value_then`, `value_now`, `value_change` as a fraction, `value_coins`): the
    cards held NOW at the prices of then, because nothing was traded while away; `top_cards`: the
    most valuable copies with their price then and now; what waits: `sealed_packs` (the inventory)
    and `sealed_total`, `free_packs` (free packs to take now), `offer` (the collector's open offer
    or null), `claimable` (rewards reached and not claimed, by kind, and `total`); `streak`
    (services/retention.streak_status: `streak_pending` says what the check-in will do)."""
    from . import chase, market, portfolio, retention
    from . import packs as pack_svc
    from .cards import card_code, card_title

    cfg = get_config()
    now = time.time() if now is None else now
    today = today or datetime.fromtimestamp(now).date()
    pending = _json(db, _welcome_key(user))
    if not isinstance(pending, dict):
        last = last_front(db, user)
        if not rt.welcome_back_due(cfg, last, now):
            return {"show": False, "away_days_needed": cfg.play.away_days}
        pending = {"since": last, "at": now}
        _front(db, user, now)  # the page that asks is in front: the absence ends here
        db.merge(AppState(key=_welcome_key(user), value=json.dumps(pending)))
        db.commit()
    since = float(pending["since"])
    state = market.catch_up(db, now)
    prices = market.Prices(db, state=state)
    hist = portfolio.value_history(db, user, prices)
    back = max(0, state["tick"] - mk.tick_of(cfg, since))  # price updates since the last visit
    value_now = hist[-1] if hist else 0
    value_then = hist[max(0, len(hist) - 1 - back)] if hist else 0

    # the most valuable copies held, with what each was worth then
    holdings = sorted(((prices.price(m, t), m, t) for m, t, _ in portfolio._holdings(db, user)
                       if t in cfg.treatments), reverse=True)[: cfg.play.top_cards]
    items = {m.id: m for m in db.scalars(select(MediaItem).where(MediaItem.id.in_([m for _, m, _ in holdings])))} if holdings else {}
    top = []
    for _, media_id, treatment in holdings:
        h = prices.history(media_id)
        factor = prices.factor(media_id, treatment)
        now_p = round(h[-1] * factor) if h else prices.price(media_id, treatment)
        then_p = round(h[max(0, len(h) - 1 - back)] * factor) if h else now_p
        m = items.get(media_id)
        top.append({
            "media_id": media_id, "treatment": treatment, "treatment_name": cfg.treatments[treatment].name,
            "title": card_title(m) if m else "", "code": card_code(m) if m else "",
            "thumb_url": f"/api/media/{media_id}/thumb" if m is not None and m.kind == "image" else None,
            "then": then_p, "now": now_p, "change": round(now_p / then_p - 1, 4) if then_p > 0 else 0.0,
        })

    inventory = pack_svc.inventory(db, user)
    daily = chase.period_goals(db, user, "day", today)
    weekly = chase.period_goals(db, user, "week", today)
    goals = sum(1 for g in daily["goals"] + weekly["goals"] if not g["claimed"] and g["progress"] >= g["target"])
    milestones = len(chase.milestones_status(db, user)["claimable"])
    levels = len(chase.mastery_status(db, user)["claimable"])
    sets = sum(1 for s in chase.category_sets(db, user) for t in s["tiers"] if t["complete"] and not t["claimed"] and t["reward"])
    ladder = retention.ladder_status(db, user, today, tags_left=False)["claimable"]
    free = pack_svc.free_pack_status(db, user, today, now)
    db.commit()  # a milestone noted as reached is kept
    return {
        "show": True,
        "since": datetime.fromtimestamp(since, tz=timezone.utc).isoformat(),
        "away_days": int(rt.away_days(since, float(pending.get("at", now)))),
        "value_then": value_then, "value_now": value_now,
        "value_change": round(value_now / value_then - 1, 4) if value_then > 0 else 0.0,
        "value_coins": value_now - value_then,
        "top_cards": top,
        "sealed_packs": inventory, "sealed_total": sum(inventory.values()),
        "free_packs": free["count"], "free_pack": free,
        "offer": market.current_offer(db, user, state),
        "claimable": {"milestones": milestones, "goals": goals, "mastery_levels": levels, "sets": sets, "ladder": ladder,
                      "total": milestones + goals + levels + sets + ladder},
        "streak": retention.streak_status(db, user, today, now),
    }


def ack_welcome_back(db: Session, user: User) -> bool:
    """The page showed the summary: it is not due again until the next long absence. Commits.
    True when one was due."""
    row = db.get(AppState, _welcome_key(user))
    if row is None:
        return False
    db.delete(row)
    db.commit()
    return True
