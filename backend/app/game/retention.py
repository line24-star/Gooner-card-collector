"""Reasons to come back (v0.10.0), as pure rules without a database: the streak with its freezes,
the free pack on a timer, the pack ladder of the day, the visits of the play log and the
welcome back. Used by the services and by the simulator. Every reward here is sealed packs.

Days are the player's local calendar days (`datetime.date`), so a day that is 23 or 25 hours long
(summer time) is one day like any other. Moments are epoch seconds.
"""

from dataclasses import dataclass, field
from datetime import date

from . import economy as eco
from .config import EconomyConfig

# ---------------------------------------------------------------- the streak


@dataclass(frozen=True)
class StreakStep:
    """What a check-in does to the streak."""

    days: int  # the streak after it
    freezes: int  # the freezes held after it
    checked_in: bool  # False: today was already checked in, nothing changed
    freezes_used: int = 0  # missed days a freeze covered
    broken_from: int | None = None  # the streak before a break that no freeze covered
    freeze_earned: bool = False
    rewards: list[dict] = field(default_factory=list)  # [{pack, count}] for the day reached


def streak_rewards(cfg: EconomyConfig, days: int) -> list[dict]:
    """The packs the check-in that reaches streak day `days` gives: every `[streak] rewards` entry
    whose `every` divides it (day 210 pays the 7-day and the 30-day reward)."""
    if days <= 0:
        return []
    return eco.pack_list(cfg, [r for r in cfg.streak.rewards if days % r.every == 0])


def streak_step(cfg: EconomyConfig, days: int, freezes: int, last_day: date | None, today: date) -> StreakStep:
    """The check-in of `today` for a streak of `days` last checked in on `last_day`.

    * the same day (or a clock set back): nothing changes
    * the next day: one more
    * days were missed: every missed day takes one freeze. When the freezes cover all of them the
      streak goes on. When they do not, they are used up and the streak breaks: `break_keeps` of it
      stays (rounded down, never below 0), once, however long the break was
    * in every case but the first, today counts as one more day, and the day reached can earn a
      freeze (every `freeze_every` days, at most `max_freezes` held) and packs (`streak_rewards`).
    """
    s = cfg.streak
    days, freezes = max(0, days), max(0, min(freezes, s.max_freezes))
    if last_day is not None and today <= last_day:
        return StreakStep(days, freezes, False)
    used, broken = 0, None
    if last_day is None:
        base = 0
    else:
        missed = (today - last_day).days - 1
        if missed <= 0:
            base = days
        elif missed <= freezes:
            base, used = days, missed
        else:
            used, broken = freezes, days
            base = int(days * s.break_keeps)
    freezes -= used
    new = base + 1
    earned = s.freeze_every > 0 and new % s.freeze_every == 0 and freezes < s.max_freezes
    return StreakStep(new, freezes + (1 if earned else 0), True, used, broken, earned, streak_rewards(cfg, new))


def next_streak_reward(cfg: EconomyConfig, days: int) -> dict | None:
    """The next streak day after `days` that pays packs: `{at_day, in_days, reward}` (`in_days`
    counted from `days`), or None without streak rewards."""
    steps = [r.every for r in cfg.streak.rewards]
    if not steps:
        return None
    at = min((days // e + 1) * e for e in steps)
    return {"at_day": at, "in_days": at - days, "reward": streak_rewards(cfg, at)}


def streak_at_risk(cfg: EconomyConfig, days: int, checked_in_today: bool, local_hour: int) -> bool:
    """The warning: it is `warn_hour` or later, today's check-in is missing and there is a streak
    worth the name (`warn_min_streak` days or more)."""
    return not checked_in_today and days >= cfg.streak.warn_min_streak and local_hour >= cfg.streak.warn_hour


def daily_free_pack(cfg: EconomyConfig, streak_days: int) -> str:
    """The pack the day's first free pack is: `[streak] daily_pack` from `daily_pack_from` days
    on, else `[free_pack] pack` ("" = no free pack)."""
    s = cfg.streak
    if cfg.free_pack.pack and s.daily_pack and s.daily_pack_from > 0 and streak_days >= s.daily_pack_from:
        return s.daily_pack
    return cfg.free_pack.pack


# ---------------------------------------------------------------- the free pack on a timer


def timed_pack_id(cfg: EconomyConfig) -> str:
    return cfg.free_pack.timed_pack or cfg.free_pack.pack


def timer_waiting(cap: int, since_tick: int | None, waiting: int, now_tick: int) -> int:
    """How many timed free packs wait at market tick `now_tick`, when `waiting` waited at
    `since_tick`: one more for every price update since, never more than `cap`.

    It follows the clock alone. Asking twice changes nothing, a restart changes nothing, and a
    clock that was set back gives nothing (the tick only counts forward). A player who was away
    for a month finds `cap` packs. `since_tick` None: the timer starts now, with nothing waiting."""
    if cap <= 0 or since_tick is None:
        return 0
    return max(0, min(cap, max(0, waiting) + max(0, now_tick - since_tick)))


# ---------------------------------------------------------------- the pack ladder of the day

LADDER_SOURCE = "ladder"  # the source of a pack the ladder paid: such a pack does not count for it


def ladder_steps(cfg: EconomyConfig, packs_today: int, tags_today: int, claimed: set[str] | frozenset = frozenset()) -> list[dict]:
    """The steps of today's ladder with their progress. `packs_today`: packs opened today that did
    not come from the ladder. `tags_today`: paid tags added today."""
    have = {"packs": packs_today, "tags": tags_today}
    out = []
    for s in cfg.ladder.steps:
        n = have[s.kind]
        out.append({
            "id": s.id, "kind": s.kind, "target": s.target, "progress": min(n, s.target),
            "reward": eco.pack_list(cfg, [s.reward]), "reached": n >= s.target, "claimed": s.id in claimed,
        })
    return out


def ladder_most(cfg: EconomyConfig) -> dict[str, int]:
    """The most packs the ladder can pay in one day, by kind of step ("packs", "tags")."""
    out = {"packs": 0, "tags": 0}
    for s in cfg.ladder.steps:
        out[s.kind] += s.reward.count
    return out


def ladder_pays_for_itself(cfg: EconomyConfig, counted_ladder_packs: bool = False) -> bool:
    """Could the ladder's own packs carry the player to its next step? Not while its packs do not
    count (the rule). If they counted: when the packs paid up to a step reach the next target.
    For the config check and the tests."""
    if not counted_ladder_packs:
        return False
    steps = sorted((s for s in cfg.ladder.steps if s.kind == "packs"), key=lambda s: s.target)
    paid = 0
    for i, s in enumerate(steps[:-1]):
        paid += s.reward.count
        if s.target + paid >= steps[i + 1].target:
            return True
    return False


# ---------------------------------------------------------------- the play log


@dataclass(frozen=True)
class Beat:
    new_session: bool  # this sign of life starts a new visit
    seconds: float  # time with the page in front to add


def heartbeat(last_front: float | None, now: float, gap_seconds: float, most_seconds: float) -> Beat:
    """A sign that the page is in front (a heartbeat with `visible`, or an action) at `now`, when
    the last one came at `last_front`.

    More than `gap_seconds` since the last one (or none before, or a clock set back): a new visit
    starts and no time is added. Otherwise the time since the last one counts as time in front, at
    most `most_seconds` (a sleeping machine sends nothing for a while)."""
    if last_front is None or now < last_front or now - last_front > gap_seconds:
        return Beat(True, 0.0)
    return Beat(False, min(now - last_front, most_seconds))


def away_days(last_front: float | None, now: float) -> float:
    return 0.0 if last_front is None else max(0.0, (now - last_front) / 86400)


def welcome_back_due(cfg: EconomyConfig, last_front: float | None, now: float) -> bool:
    """A return worth a summary: the page was last in front `[play] away_days` days ago or longer.
    Never on the very first visit."""
    return last_front is not None and away_days(last_front, now) >= cfg.play.away_days


# ---------------------------------------------------------------- what to announce

ANNOUNCE_KINDS = ("free_pack", "offer", "streak", "deal", "rush")
