"""Reasons to come back (v0.10.0), against the database: the streak with its freezes, the free pack
on a timer, the pack ladder of the day, and the list of things worth a notification. The rules
are in game/retention.py. Every reward here is sealed packs (the coin rule of v0.9.0).

"Today" is the player's local day, as everywhere else (`date.today()`); "now" is epoch seconds.
Both can be passed in, so no test waits for the clock.
"""

import json
import threading
import time
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..game import economy as eco
from ..game import goals as gl
from ..game import market as mk
from ..game import retention as rt
from ..game.config import get_config
from ..models import AppState, Pack, Transaction, User
from .rewards import claim_reply, grant_packs
from .wallet import already_paid, mark_claimed

NOTIFY_KEY = "notifications"  # the switches per kind: a setting, kept by a game reset

_lock = threading.Lock()  # one claim of a free pack at a time (two requests must not take the same one)


def _json(db: Session, key: str):
    row = db.get(AppState, key)
    if row is None or not row.value:
        return None
    try:
        return json.loads(row.value)
    except ValueError:
        return None


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat()


def _local_day(now: float) -> date:
    return datetime.fromtimestamp(now).date()


# ---------------------------------------------------------------- the streak


def _last_day(user: User) -> date | None:
    try:
        return date.fromisoformat(user.last_active_day) if user.last_active_day else None
    except ValueError:
        return None


def check_in(db: Session, user: User, today: date | None = None) -> dict:
    """The daily check-in: the streak moves on (game/retention.streak_step), a freeze may be used
    or earned, and the packs of the day reached go sealed into the inventory. It pays no coins.
    The caller commits. `checked_in` False: today was already checked in and nothing changed."""
    cfg = get_config()
    today = today or date.today()
    step = rt.streak_step(cfg, user.streak_days or 0, user.streak_freezes or 0, _last_day(user), today)
    if not step.checked_in:
        return {"checked_in": False, "streak_reward": [], "freeze_used": 0, "streak_broken_from": None,
                "freeze_earned": False}
    user.streak_days, user.streak_freezes = step.days, step.freezes
    user.last_active_day = today.isoformat()
    given: list[dict] = []
    if step.rewards and mark_claimed(db, user, "streak_reward", dedupe_key=f"streak:{user.id}:{today.isoformat()}",
                                     ref=f"day:{step.days}"):
        given = grant_packs(db, user, step.rewards, "streak")
    info = {"day": today.isoformat(), "streak_days": step.days, "freeze_used": step.freezes_used,
            "streak_broken_from": step.broken_from, "freeze_earned": step.freeze_earned, "reward": given}
    db.merge(AppState(key=f"streak_last:{user.id}", value=json.dumps(info)))
    from . import playlog  # late: playlog reads this module for the welcome back

    playlog.note(db, user, checked_in=True, day=today)
    db.flush()
    return {"checked_in": True, "streak_reward": given, "freeze_used": step.freezes_used,
            "streak_broken_from": step.broken_from, "freeze_earned": step.freeze_earned}


def streak_status(db: Session, user: User, today: date | None = None, now: float | None = None) -> dict:
    """The streak for the wallet and the chase overview.

    streak_days / freezes: as stored (the streak of the last check-in).
    checked_in_today, streak_at_risk: see `game/retention.streak_at_risk`.
    next_streak_reward: `{in_days, at_day, reward}`: check-ins still to do (today's included while
    it is missing) until a day that pays packs.
    streak_pending: what a check-in right now would do (`{streak_days, freeze_used,
    streak_broken_from, freeze_earned, reward}`), None once today is checked in.
    last_checkin: what the last one did (`{day, streak_days, freeze_used, streak_broken_from,
    freeze_earned, reward}`), None before the first."""
    cfg = get_config()
    now = time.time() if now is None else now
    today = today or _local_day(now)
    last = _last_day(user)
    days, freezes = user.streak_days or 0, user.streak_freezes or 0
    checked = last is not None and last >= today
    pending, base = None, days
    if not checked:
        step = rt.streak_step(cfg, days, freezes, last, today)
        pending = {"streak_days": step.days, "freeze_used": step.freezes_used, "streak_broken_from": step.broken_from,
                   "freeze_earned": step.freeze_earned, "reward": step.rewards}
        base = step.days - 1
    return {
        "streak_days": days,
        "freezes": freezes,
        "max_freezes": cfg.streak.max_freezes,
        "freeze_every": cfg.streak.freeze_every,
        "checked_in_today": checked,
        "streak_at_risk": rt.streak_at_risk(cfg, days, checked, datetime.fromtimestamp(now).hour),
        "next_streak_reward": rt.next_streak_reward(cfg, base),
        "streak_pending": pending,
        "last_checkin": _json(db, f"streak_last:{user.id}"),
        "daily_pack": rt.daily_free_pack(cfg, pending["streak_days"] if pending else days) or None,
        "daily_pack_from": cfg.streak.daily_pack_from,
        "warn_hour": cfg.streak.warn_hour,
    }


# ---------------------------------------------------------------- the free pack on a timer


def _timer_key(user: User) -> str:
    return f"free_pack_timer:{user.id}"


def timer(db: Session, user: User, now: float | None = None) -> dict:
    """The timed free pack: one arrives with every market price update, at most `timer_cap` wait.

    Reading it changes nothing (the count follows from the stored tick and the clock), except the
    very first time, when the timer is started with nothing waiting.
    `{pack, waiting, cap, every_hours, next_at, newest_at}`: `next_at` is when the next one arrives
    (None while the cap is reached or the timer is off), `newest_at` when the newest waiting one came."""
    cfg = get_config()
    cap, pack = cfg.free_pack.timer_cap, rt.timed_pack_id(cfg)
    out = {"pack": pack or None, "waiting": 0, "cap": cap, "every_hours": cfg.market.tick_hours,
           "next_at": None, "newest_at": None}
    if cap <= 0 or not pack:
        out["pack"], out["cap"] = None, 0
        return out
    now = time.time() if now is None else now
    tick = mk.tick_of(cfg, now)
    state = _json(db, _timer_key(user))
    if not isinstance(state, dict) or "tick" not in state:
        state = {"tick": tick, "waiting": 0}
        try:
            db.merge(AppState(key=_timer_key(user), value=json.dumps(state)))
            db.commit()
        except IntegrityError:  # two first requests at once: the other one started the timer
            db.rollback()
            state = _json(db, _timer_key(user)) or state
    since, stored = int(state["tick"]), int(state.get("waiting", 0))
    waiting = rt.timer_waiting(cap, since, stored, tick)
    out["waiting"] = waiting
    if waiting < cap:
        out["next_at"] = _iso(mk.tick_start(cfg, max(tick, since) + 1))
    if waiting > stored:  # the newest one arrived with the update that filled the last place
        out["newest_at"] = _iso(mk.tick_start(cfg, min(tick, since + (cap - stored))))
    elif waiting > 0:
        out["newest_at"] = _iso(mk.tick_start(cfg, since))
    return out


def take_timed(db: Session, user: User, now: float | None = None) -> str | None:
    """Take one waiting timed pack off the timer (the caller adds the Pack row and commits).
    Returns its pack id, or None when none waits."""
    cfg = get_config()
    now = time.time() if now is None else now
    status = timer(db, user, now)
    if status["waiting"] <= 0:
        return None
    state = _json(db, _timer_key(user)) or {}
    tick = max(mk.tick_of(cfg, now), int(state.get("tick", 0)))  # a clock set back never moves the timer back
    db.merge(AppState(key=_timer_key(user), value=json.dumps({"tick": tick, "waiting": status["waiting"] - 1})))
    return status["pack"]


def claim_lock() -> threading.Lock:
    return _lock


# ---------------------------------------------------------------- the pack ladder of the day


class NoSuchStep(Exception):
    pass


class StepNotClaimable(Exception):
    pass


def ladder_counts(db: Session, user: User, today: date) -> tuple[int, int]:
    """(packs opened today that did not come from the ladder, paid tags added today).

    A pack counts for the day it was opened on. Tags are counted as the goals count them: one per
    "tag" row of the ledger since local midnight, so a removed tag no longer counts and a tag that
    refills a slot counts for the day the slot was first paid (no adding and removing for a step)."""
    since = gl.day_start(today)
    packs = db.scalar(
        select(func.count(Pack.id)).where(Pack.user_id == user.id, Pack.opened_at.is_not(None), Pack.opened_at >= since,
                                          Pack.source != rt.LADDER_SOURCE)
    ) or 0
    tags = db.scalar(
        select(func.count(Transaction.id)).where(Transaction.user_id == user.id, Transaction.reason == "tag",
                                                 Transaction.created_at >= since)
    ) or 0
    return packs, tags


def _ladder_key(user: User, today: date, step_id: str) -> str:
    return f"ladder:{user.id}:{today.isoformat()}:{step_id}"


def ladder_status(db: Session, user: User, today: date | None = None, tags_left: bool = True) -> dict:
    """Today's ladder: `{day, ends_at, packs_today, tags_today, steps, claimable, claimable_packs,
    tags_possible}`. A step: `{id, kind, target, progress, reward, reached, claimed}`.

    `tags_possible` (only with `tags_left`): False when no tag on an owned card would still pay,
    so the tag steps cannot move today."""
    cfg = get_config()
    today = today or date.today()
    packs, tags = ladder_counts(db, user, today)
    claimed = {s.id for s in cfg.ladder.steps if already_paid(db, _ladder_key(user, today, s.id))}
    steps = rt.ladder_steps(cfg, packs, tags, claimed)
    waiting = [s for s in cfg.ladder.steps
               if s.id not in claimed and (packs if s.kind == "packs" else tags) >= s.target]
    out = {
        "day": today.isoformat(), "ends_at": gl.day_end(today).isoformat(),
        "packs_today": packs, "tags_today": tags, "steps": steps,
        "claimable": len(waiting), "claimable_packs": eco.pack_list(cfg, [s.reward for s in waiting]),
    }
    if tags_left:
        from . import chase  # late: chase imports this module for the overview

        out["tags_possible"] = chase.paying_tags_left(db, user) > 0
    return out


def claim_ladder(db: Session, user: User, step_id: str, today: date | None = None) -> dict:
    """Give a reached step of today's ladder its packs, once. Returns the claim reply plus `ladder`."""
    cfg = get_config()
    today = today or date.today()
    step = next((s for s in cfg.ladder.steps if s.id == step_id), None)
    if step is None:
        raise NoSuchStep(step_id)
    packs, tags = ladder_counts(db, user, today)
    if (packs if step.kind == "packs" else tags) < step.target:
        raise StepNotClaimable(step_id)
    try:
        if mark_claimed(db, user, "ladder", dedupe_key=_ladder_key(user, today, step_id), ref=step_id) is None:
            raise StepNotClaimable(step_id)
        given = grant_packs(db, user, eco.pack_list(cfg, [step.reward]), rt.LADDER_SOURCE)
        db.commit()
    except IntegrityError:  # a second click arrived at the same moment
        db.rollback()
        raise StepNotClaimable(step_id) from None
    return claim_reply(db, user, given, ladder=ladder_status(db, user, today, tags_left=False))


# ---------------------------------------------------------------- what to announce


def notify_settings(db: Session) -> dict[str, bool]:
    """The switch per kind of notification. All off until the player switches one on."""
    stored = _json(db, NOTIFY_KEY)
    stored = stored if isinstance(stored, dict) else {}
    return {k: bool(stored.get(k, False)) for k in rt.ANNOUNCE_KINDS}


def set_notify(db: Session, changes: dict[str, bool]) -> dict[str, bool]:
    """Change some switches (unknown kinds raise ValueError). Commits."""
    unknown = set(changes) - set(rt.ANNOUNCE_KINDS)
    if unknown:
        raise ValueError(f"Unknown notification kinds: {sorted(unknown)}")
    now = {**notify_settings(db), **{k: bool(v) for k, v in changes.items()}}
    db.merge(AppState(key=NOTIFY_KEY, value=json.dumps(now)))
    db.commit()
    return now


def announcements(db: Session, user: User, now: float | None = None, today: date | None = None) -> dict:
    """Everything that is worth telling the player about right now or soon, for the count in the
    window title and for system notifications.

    `items`: `[{id, kind, title, text, at, until, href, notify}]`, ordered by `at`.
    * `id` is stable for the thing it names (this day's free pack, this offer, this deal window),
      so the page can show each one once, however often it asks.
    * `at` is when it is (or becomes) true; an item whose `at` is still ahead is listed so the
      open page can show it at that moment without asking again. `until`: when it is over (or null).
    * `notify`: the player's switch for this kind (`settings`). The page counts every item whose
      `at` has come and sends a system notification only for those with `notify`.
    Reading it changes nothing."""
    from . import market, offers
    from . import packs as pack_svc
    from .cards import card_title
    from ..models import MediaItem

    cfg = get_config()
    now = time.time() if now is None else now
    today = today or _local_day(now)
    switches = notify_settings(db)
    day_start = gl.day_start(today).timestamp()
    day_end = gl.day_end(today).timestamp()
    items: list[dict] = []

    def add(kind: str, ident: str, title: str, text: str, at: float, until: float | None, href: str) -> None:
        items.append({"id": f"{kind}:{ident}", "kind": kind, "title": title, "text": text, "at": _iso(at),
                      "until": _iso(until) if until else None, "href": href, "notify": switches[kind]})

    def pack_name(pid: str | None) -> str:
        return cfg.packs[pid].name if pid in cfg.packs else "pack"

    free = pack_svc.free_pack_status(db, user, today, now)
    if free["daily_pack"] and not free["claimed_today"] and free["has_media"]:
        if free["needs_checkin"]:
            add("free_pack", f"daily:{today.isoformat()}", "Today's free pack", f"Check in and take your free {pack_name(free['daily_pack'])}.",
                day_start, day_end, "#/packs")
        else:
            add("free_pack", f"daily:{today.isoformat()}", "Your free pack is ready",
                f"Today's free {pack_name(free['daily_pack'])} waits in the shop.", day_start, day_end, "#/packs")
    timed = free["timed"]
    if timed["cap"] and free["has_media"]:
        if timed["waiting"] > 0 and timed["newest_at"]:
            at = datetime.fromisoformat(timed["newest_at"]).timestamp()
            n = timed["waiting"]
            add("free_pack", f"timed:{mk.tick_of(cfg, at)}", "A free pack has arrived",
                f"{n} free {pack_name(timed['pack'])}{'s wait' if n > 1 else ' waits'} in the shop"
                + (f" ({n} of {timed['cap']}: no more arrive until you take one)." if n >= timed["cap"] else "."),
                at, None, "#/packs")
        if timed["next_at"]:
            at = datetime.fromisoformat(timed["next_at"]).timestamp()
            add("free_pack", f"timed:{mk.tick_of(cfg, at)}", "A free pack has arrived",
                f"A free {pack_name(timed['pack'])} came with the price update.", at, None, "#/packs")

    state = market.catch_up(db, now)
    offer = market.current_offer(db, user, state)
    if offer:
        m = db.get(MediaItem, offer["media_id"])
        tname = cfg.treatments[offer["treatment"]].name if offer["treatment"] in cfg.treatments else offer["treatment"]
        add("offer", f"{state['tick']}:{offer['media_id']}:{offer['treatment']}", "A collector made an offer",
            f"{offer['price']:,} coins for your {tname} copy of {card_title(m) if m else 'a card'} "
            f"(the market pays {offer['sell_price']:,}).",
            mk.tick_start(cfg, state["tick"]), datetime.fromisoformat(offer["expires_at"]).timestamp(), "#/market")

    streak = streak_status(db, user, today, now)
    if not streak["checked_in_today"] and streak["streak_days"] >= cfg.streak.warn_min_streak:
        last = _last_day(user)
        alive = last is not None and (today - last).days == 1  # yesterday was checked in: today decides
        warn_at = datetime.combine(today, datetime.min.time()).replace(hour=cfg.streak.warn_hour).timestamp()
        d = streak["streak_days"]
        if not alive:
            text = "Check in to carry on." if not streak["streak_pending"]["streak_broken_from"] else \
                f"Your {d}-day streak broke. Check in to carry on from day {streak['streak_pending']['streak_days']}."
        elif streak["freezes"] > 0:
            text = f"Day {d} of your streak: check in before midnight, or it costs one of your {streak['freezes']} freezes."
        else:
            text = f"Day {d} of your streak: check in before midnight, or it is cut to {int(d * cfg.streak.break_keeps)} days."
        add("streak", today.isoformat(), "Your streak is waiting", text, warn_at, day_end, "#/home")

    deal = offers.deal(db, user, now)
    if deal and deal["left"] > 0:
        length = cfg.deal.hours * 3600
        add("deal", str(deal["window"]), f"{pack_name(deal['pack'])}: {round(deal['discount'] * 100)}% off",
            f"{deal['price']:,} instead of {deal['full_price']:,} coins, {deal['left']} left.",
            deal["window"] * length, (deal["window"] + 1) * length, "#/packs")

    rush = offers.rush(db, user, now, today)
    if rush["minutes"] > 0 and (rush["available"] or rush["available_at"]):
        at = datetime.fromisoformat(rush["available_at"]).timestamp() if rush["available_at"] else day_start
        if at < day_end:
            add("rush", today.isoformat(), "The tag rush is ready",
                f"Start it and every tag pays ×{rush['multiplier']:g} for {rush['minutes']} minutes.", at, day_end, "#/organize")

    items.sort(key=lambda i: (i["at"], i["id"]))
    return {"now": _iso(now), "items": items, "settings": switches}
