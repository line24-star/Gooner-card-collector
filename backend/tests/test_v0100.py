"""v0.10.0, the server side of "reasons to come back": the play log (S1), the free pack on a timer
(S2), the streak with freezes (S3), what to announce (S4), the pack ladder of the day (S5), the
welcome back (S6), what a pack does for versions (S7), the exact distance to a milestone (S8), a
review that pays no coins (D2), the coin history's names (F4), a strict config without unused
settings (F5) and old thumbnails (F6). No test waits for the clock: days and moments are passed in."""

import json
import random
import tomllib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import settings
from app.db import SessionLocal
from app.game import economy as eco
from app.game import ledger
from app.game import market as mk
from app.game import packs as gp
from app.game import retention as rt
from app.game.config import CONFIG_PATH, EconomyConfig, get_config
from app.main import app
from app.models import AppState, CollectionEntry, MediaItem, Pack, PlayDay, Tag, Transaction
from app.services import chase, organize, playlog, retention, rewards, thumbs
from app.services import packs as pack_svc
from app.services.wallet import credit, local_user
from tests.test_chase import media, own

cfg = get_config()
D = date(2026, 6, 10)  # a Wednesday


@pytest.fixture
def db():
    s = SessionLocal()
    yield s
    s.close()


@pytest.fixture
def client():
    with TestClient(app, headers={"X-MCO-Client": "1"}) as c:
        yield c


def noon(d: date, hour: int = 12, minute: int = 0) -> float:
    """A local moment as epoch seconds."""
    return datetime(d.year, d.month, d.day, hour, minute).timestamp()


def opened(db, user, n: int, source: str = "bought", day: date = D, pack: str = "standard") -> None:
    """n packs opened at noon of `day` (rows as open_pack leaves them)."""
    at = datetime.fromtimestamp(noon(day), tz=timezone.utc)
    for _ in range(n):
        db.add(Pack(user_id=user.id, pack_type=pack, source=source, cost=0, opened_at=at, created_at=at,
                    contents_json=json.dumps({"pack": pack, "pulls": []})))
    db.commit()


def sealed(db) -> dict:
    return rewards.inventory(db, local_user(db))


def coins(db) -> int:
    db.expire_all()
    return local_user(db).coins


# ================================================================ S3: the streak (pure rules)


def run_streak(days: list[date], streak=0, freezes=0, last=None):
    """Check in on each of `days` in turn; returns the last step."""
    step = None
    for d in days:
        step = rt.streak_step(cfg, streak, freezes, last, d)
        streak, freezes, last = step.days, step.freezes, d
    return step


def test_the_streak_grows_without_a_cap():
    days = [D + timedelta(days=i) for i in range(400)]
    assert run_streak(days).days == 400  # v0.9.0 had nothing after day 9; nothing stops it now


def test_a_second_check_in_on_the_same_day_changes_nothing():
    step = rt.streak_step(cfg, 5, 1, D, D)
    assert (step.days, step.freezes, step.checked_in, step.rewards) == (5, 1, False, [])
    # a clock that was set back is the same day as far as the streak goes
    assert rt.streak_step(cfg, 5, 1, D, D - timedelta(days=3)).checked_in is False


def test_a_freeze_is_earned_every_seventh_day_and_at_most_two_are_held():
    earned = []
    streak, freezes, last = 0, 0, None
    for i in range(30):
        step = rt.streak_step(cfg, streak, freezes, last, D + timedelta(days=i))
        streak, freezes, last = step.days, step.freezes, D + timedelta(days=i)
        if step.freeze_earned:
            earned.append(step.days)
    assert earned == [7, 14] and freezes == cfg.streak.max_freezes == 2  # day 21 and 28: already two held


def test_a_freeze_covers_one_missed_day_by_itself():
    step = rt.streak_step(cfg, 10, 1, D, D + timedelta(days=2))  # one day missed
    assert (step.days, step.freezes, step.freezes_used, step.broken_from) == (11, 0, 1, None)
    two = rt.streak_step(cfg, 10, 2, D, D + timedelta(days=3))  # two days missed, two freezes
    assert (two.days, two.freezes, two.freezes_used, two.broken_from) == (11, 0, 2, None)


def test_a_break_without_a_freeze_halves_the_streak():
    step = rt.streak_step(cfg, 11, 0, D, D + timedelta(days=2))
    assert step.broken_from == 11 and step.days == 11 // 2 + 1 == 6  # half, rounded down, and today counts
    assert rt.streak_step(cfg, 1, 0, D, D + timedelta(days=2)).days == 1  # 1 → 0, and today: never below
    assert rt.streak_step(cfg, 0, 0, D, D + timedelta(days=9)).days == 1
    # a long break halves once, not once per missed day
    assert rt.streak_step(cfg, 40, 0, D, D + timedelta(days=30)).days == 21


def test_freezes_that_do_not_cover_the_break_are_used_up():
    step = rt.streak_step(cfg, 20, 2, D, D + timedelta(days=4))  # three days missed, two freezes
    assert (step.days, step.freezes, step.freezes_used, step.broken_from) == (11, 0, 2, 20)


def test_streak_rewards_are_packs_on_every_7th_and_30th_day():
    by_day = {d: rt.streak_rewards(cfg, d) for d in range(1, 211)}
    assert by_day[7] == [{"pack": "deluxe", "count": 1}] == by_day[14] == by_day[203]
    assert by_day[30] == [{"pack": "premium", "count": 1}] == by_day[60]
    assert by_day[210] == [{"pack": "deluxe", "count": 1}, {"pack": "premium", "count": 1}]  # both divide it
    assert all(not r for d, r in by_day.items() if d % 7 and d % 30)
    assert rt.streak_step(cfg, 6, 0, D, D + timedelta(days=1)).rewards == by_day[7]
    assert rt.next_streak_reward(cfg, 0) == {"at_day": 7, "in_days": 7, "reward": by_day[7]}
    assert rt.next_streak_reward(cfg, 28)["at_day"] == 30 and rt.next_streak_reward(cfg, 30)["at_day"] == 35


def test_breaking_the_streak_on_purpose_earns_no_reward_sooner():
    """Day 14 pays a Deluxe. Breaking there and climbing back to 14 must not beat walking on to 21."""
    walk = [D + timedelta(days=i) for i in range(1, 8)]  # 7 check-ins from day 14: reaches 21
    assert run_streak(walk, 14, 0, D).days == 21
    broken = rt.streak_step(cfg, 14, 0, D, D + timedelta(days=2))  # miss one day
    assert broken.days == 8  # the next reward is day 14 again: 6 more check-ins, 8 days after the break began
    assert rt.next_streak_reward(cfg, broken.days)["in_days"] == 6


@pytest.mark.parametrize("change", [date(2026, 3, 29), date(2026, 10, 25), date(2026, 3, 8), date(2026, 11, 1)])
def test_summer_time_does_not_touch_the_streak(change):
    """The day the clocks change is 23 or 25 hours long. A streak counts calendar days, so a
    check-in late on the day before and early on the day after are still neighbours."""
    before, after = change - timedelta(days=1), change + timedelta(days=1)
    step = run_streak([before, change, after])
    assert step.days == 3 and step.broken_from is None and step.freezes_used == 0
    # the same through the local clock: 23:59 and 00:01 are two days, 00:01 and 23:59 one
    late = datetime.fromtimestamp(noon(before, 23, 59)).date()
    early = datetime.fromtimestamp(noon(change, 0, 1)).date()
    assert (early - late).days == 1
    assert rt.streak_step(cfg, 4, 0, late, early).days == 5
    assert rt.streak_step(cfg, 4, 0, early, datetime.fromtimestamp(noon(change, 23, 59)).date()).checked_in is False


def test_the_warning_from_six_in_the_evening():
    assert rt.streak_at_risk(cfg, 5, False, 18) and rt.streak_at_risk(cfg, 2, False, 23)
    assert not rt.streak_at_risk(cfg, 5, False, 17)  # too early
    assert not rt.streak_at_risk(cfg, 5, True, 20)  # checked in
    assert not rt.streak_at_risk(cfg, 1, False, 20)  # nothing to lose yet


def test_from_day_seven_the_daily_free_pack_is_a_deluxe():
    assert rt.daily_free_pack(cfg, 6) == "standard" and rt.daily_free_pack(cfg, 7) == "deluxe"
    assert rt.daily_free_pack(cfg, 300) == "deluxe"


# ================================================================ S3: the streak against the database


def test_a_check_in_gives_the_days_packs_sealed_and_no_coins(db):
    u = local_user(db)
    before = u.coins
    u.streak_days, u.last_active_day = 6, (D - timedelta(days=1)).isoformat()
    db.commit()
    out = retention.check_in(db, u, D)
    db.commit()
    assert out == {"checked_in": True, "streak_reward": [{"pack": "deluxe", "count": 1}], "freeze_used": 0,
                   "streak_broken_from": None, "freeze_earned": True}
    assert (u.streak_days, u.streak_freezes, coins(db)) == (7, 1, before)
    assert sealed(db)["deluxe"] == 1
    pack = db.scalars(select(Pack)).one()
    assert pack.source == "streak" and pack.cost == 0 and pack.opened_at is None
    assert retention.check_in(db, u, D)["checked_in"] is False and sealed(db)["deluxe"] == 1  # once a day
    assert not db.scalars(select(Transaction).where(Transaction.amount != 0, Transaction.reason != "starting_grant")).all()


def test_the_streak_in_the_wallet_and_at_the_check_in(client):
    w = client.get("/api/economy/wallet").json()
    assert (w["streak_days"], w["freezes"], w["checked_in_today"], w["last_checkin"]) == (0, 0, False, None)
    assert w["next_streak_reward"] == {"at_day": 7, "in_days": 7, "reward": [{"pack": "deluxe", "count": 1}]}
    assert w["streak_pending"]["streak_days"] == 1 and w["streak_at_risk"] is False  # no streak to lose yet
    r = client.post("/api/economy/checkin").json()
    assert r["checked_in"] is True and r["streak_days"] == 1 and r["streak_reward"] == []
    assert r["freeze_used"] == 0 and r["streak_broken_from"] is None and r["freezes"] == 0
    assert r["next_streak_reward"]["in_days"] == 6 and r["streak_pending"] is None
    assert r["last_checkin"]["streak_days"] == 1 and set(r["inventory"]) == set(cfg.packs)
    again = client.post("/api/economy/checkin").json()
    assert again["checked_in"] is False and again["streak_days"] == 1
    o = client.get("/api/economy/chase").json()
    assert o["streak"]["streak_days"] == 1 and o["streak"]["checked_in_today"] is True


def test_the_status_says_what_a_check_in_would_do_and_when_it_is_at_risk(db):
    u = local_user(db)
    u.streak_days, u.streak_freezes, u.last_active_day = 12, 0, (D - timedelta(days=1)).isoformat()
    db.commit()
    s = retention.streak_status(db, u, D, noon(D, 17, 59))
    assert s["streak_at_risk"] is False and s["checked_in_today"] is False
    assert s["streak_pending"] == {"streak_days": 13, "freeze_used": 0, "streak_broken_from": None,
                                   "freeze_earned": False, "reward": []}
    assert s["next_streak_reward"]["in_days"] == 2  # today's check-in (13) and one more (14)
    assert retention.streak_status(db, u, D, noon(D, 18, 0))["streak_at_risk"] is True
    # two days later, nothing done: the check-in will halve it
    later = D + timedelta(days=2)
    s = retention.streak_status(db, u, later, noon(later, 9))
    assert s["streak_pending"]["streak_broken_from"] == 12 and s["streak_pending"]["streak_days"] == 7
    out = retention.check_in(db, u, later)
    db.commit()
    assert out["streak_broken_from"] == 12 and u.streak_days == 7 and out["streak_reward"] == [{"pack": "deluxe", "count": 1}]
    s = retention.streak_status(db, u, later, noon(later, 20))
    assert s["streak_at_risk"] is False and s["last_checkin"]["streak_broken_from"] == 12


def test_a_freeze_is_used_by_the_check_in_and_reported(db):
    u = local_user(db)
    u.streak_days, u.streak_freezes, u.last_active_day = 20, 2, (D - timedelta(days=2)).isoformat()
    db.commit()
    out = retention.check_in(db, u, D)
    db.commit()
    assert out["freeze_used"] == 1 and out["streak_broken_from"] is None and u.streak_days == 21 and u.streak_freezes == 2
    assert out["freeze_earned"] is True  # day 21: the freeze that was used is earned back


# ================================================================ S2: the free pack on a timer


def test_the_timer_follows_the_clock_and_stops_at_the_cap():
    cap = cfg.free_pack.timer_cap
    assert cap == 2 and cfg.market.tick_hours == 6
    assert rt.timer_waiting(cap, None, 0, 500) == 0  # just started
    assert [rt.timer_waiting(cap, 500, 0, 500 + i) for i in range(5)] == [0, 1, 2, 2, 2]
    assert rt.timer_waiting(cap, 500, 1, 501) == 2 and rt.timer_waiting(cap, 500, 2, 9999) == 2
    assert rt.timer_waiting(cap, 500, 1, 400) == 1  # a clock set back gives nothing and takes nothing
    assert rt.timer_waiting(0, 500, 5, 900) == 0  # switched off


def test_missed_updates_give_at_most_the_cap_and_asking_again_gives_nothing(db):
    u = local_user(db)
    media(db, 10)
    t0 = mk.tick_start(cfg, 300_000) + 60
    tick = cfg.market.tick_hours * 3600
    assert pack_svc.free_pack_status(db, u, D, t0)["timed"]["waiting"] == 0  # the timer starts here
    for _ in range(5):  # page loads, a restart: the same answer every time
        assert pack_svc.free_pack_status(db, u, D, t0 + 100)["count"] == 0
    with SessionLocal() as other:  # "a restart": another session reads the stored timer
        assert pack_svc.free_pack_status(other, local_user(other), D, t0 + tick)["timed"]["waiting"] == 1
    month = t0 + 120 * tick  # the app was closed for a month
    status = pack_svc.free_pack_status(db, u, D, month)
    assert status["timed"]["waiting"] == 2 == status["count"] and status["timed"]["next_at"] is None
    assert status["available"] is True and status["needs_checkin"] is True  # the timed ones need no check-in
    assert pack_svc.claim_free_pack(db, u, D, month)["kind"] == "timed"
    assert pack_svc.claim_free_pack(db, u, D, month)["kind"] == "timed"
    with pytest.raises(pack_svc.NoFreePack):
        pack_svc.claim_free_pack(db, u, D, month)
    assert sealed(db)["standard"] == 2 and all(p.source == "free" and p.cost == 0 for p in db.scalars(select(Pack)))
    # the next one comes with the next update, and not by setting the clock back and forth
    assert pack_svc.free_pack_status(db, u, D, month - 50 * tick)["count"] == 0
    assert pack_svc.free_pack_status(db, u, D, month)["count"] == 0
    after = pack_svc.free_pack_status(db, u, D, month + tick)
    assert after["count"] == 1 and after["timed"]["next_at"] is not None


def test_the_daily_pack_comes_first_and_keeps_its_rule(db):
    u = local_user(db)
    media(db, 10)
    t0 = mk.tick_start(cfg, 300_000) + 60
    pack_svc.free_pack_status(db, u, D, t0)
    later = t0 + cfg.market.tick_hours * 3600
    rewards.daily_checkin(db, u, D)
    db.commit()
    status = pack_svc.free_pack_status(db, u, D, later)
    assert status["daily_available"] is True and status["count"] == 2 and status["pack"] == "standard"
    first = pack_svc.claim_free_pack(db, u, D, later)
    assert first["kind"] == "daily" and first["free_pack"]["claimed_today"] is True and first["free_pack"]["count"] == 1
    assert pack_svc.claim_free_pack(db, u, D, later)["kind"] == "timed"
    with pytest.raises(pack_svc.NoFreePack):
        pack_svc.claim_free_pack(db, u, D, later)
    # from day 7 the daily one is a Deluxe, the timed ones stay Standard
    u.streak_days, u.last_active_day = 6, D.isoformat()
    db.commit()
    tomorrow = D + timedelta(days=1)
    rewards.daily_checkin(db, u, tomorrow)
    db.commit()
    status = pack_svc.free_pack_status(db, u, tomorrow, later)
    assert status["daily_pack"] == "deluxe" == status["pack"] and status["timed"]["pack"] == "standard"
    assert pack_svc.claim_free_pack(db, u, tomorrow, later)["pack_id"] == "deluxe"


def test_the_free_pack_endpoint_takes_one_at_a_time(client):
    with SessionLocal() as db:
        media(db, 12)
        u = local_user(db)
        now = datetime.now().timestamp()
        db.merge(AppState(key=f"free_pack_timer:{u.id}", value=json.dumps({"tick": mk.tick_of(cfg, now) - 9, "waiting": 0})))
        db.commit()
    w = client.get("/api/economy/wallet").json()["free_pack"]
    assert w["count"] == 2 and w["timed"]["cap"] == 2 and w["available"] is True
    assert client.post("/api/economy/checkin").json()["free_pack"]["count"] == 3
    kinds = [client.post("/api/packs/free/claim").json()["kind"] for _ in range(3)]
    assert kinds == ["daily", "timed", "timed"]
    assert client.post("/api/packs/free/claim").status_code == 409


# ================================================================ S5: the pack ladder


def test_ladder_steps_and_what_counts():
    steps = rt.ladder_steps(cfg, 6, 12, {"packs-3"})
    by = {s["id"]: s for s in steps}
    assert [s["target"] for s in steps if s["kind"] == "packs"] == [3, 6, 10, 15]
    assert by["packs-3"]["reached"] and by["packs-3"]["claimed"] and by["packs-6"]["reached"] and not by["packs-6"]["claimed"]
    assert by["packs-10"]["progress"] == 6 and not by["packs-10"]["reached"]
    assert [s["target"] for s in steps if s["kind"] == "tags"] == [5, 15, 40]
    assert by["tags-5"]["reached"] and not by["tags-15"]["reached"] and by["tags-15"]["progress"] == 12
    assert all(s["reward"] and all(r["pack"] in cfg.packs for r in s["reward"]) for s in steps)  # D3: sealed packs only


def test_the_ladder_cannot_pay_for_itself():
    """Its own packs do not count (the rule). And even if they did, every step asks for more packs
    than all the steps before it have paid, at these numbers."""
    assert rt.ladder_pays_for_itself(cfg) is False
    assert rt.ladder_pays_for_itself(cfg, counted_ladder_packs=True) is False
    loose = cfg.model_copy(deep=True)
    loose.ladder.steps[0].reward.count = 3  # 3 packs at step 3 would carry the player to step 6
    assert rt.ladder_pays_for_itself(loose, counted_ladder_packs=True) is True
    assert rt.ladder_pays_for_itself(loose) is False  # which is why they do not count


def test_packs_from_the_ladder_do_not_count_for_the_ladder(db):
    u = local_user(db)
    opened(db, u, 2, "bought")
    opened(db, u, 1, "free")
    opened(db, u, 1, "goal")  # a reward pack counts
    opened(db, u, 30, rt.LADDER_SOURCE)  # these never do
    opened(db, u, 5, "bought", D - timedelta(days=1))  # yesterday's packs are yesterday's
    status = retention.ladder_status(db, u, D)
    assert status["packs_today"] == 4 and status["claimable"] == 1
    assert [s["id"] for s in status["steps"] if s["reached"]] == ["packs-3"]


def test_a_step_is_claimed_once_a_day_and_pays_sealed_packs(db):
    u = local_user(db)
    before = u.coins
    opened(db, u, 10)
    with pytest.raises(retention.StepNotClaimable):
        retention.claim_ladder(db, u, "packs-15", D)
    with pytest.raises(retention.NoSuchStep):
        retention.claim_ladder(db, u, "nope", D)
    out = retention.claim_ladder(db, u, "packs-10", D)
    assert out["packs"] == [{"pack": "standard", "count": 1}] and out["coins"] == before == coins(db)
    assert out["inventory"]["standard"] == 1 and out["ladder"]["claimable"] == 2  # packs-3 and packs-6 still wait
    with pytest.raises(retention.StepNotClaimable):
        retention.claim_ladder(db, u, "packs-10", D)
    row = db.scalars(select(Pack).where(Pack.opened_at.is_(None))).one()
    assert row.source == rt.LADDER_SOURCE and row.cost == 0
    # tomorrow the ladder starts again
    tomorrow = D + timedelta(days=1)
    assert retention.ladder_status(db, u, tomorrow)["packs_today"] == 0
    opened(db, u, 10, day=tomorrow)
    opened(db, u, 5, day=tomorrow)
    assert retention.claim_ladder(db, u, "packs-15", tomorrow)["packs"] == [{"pack": "deluxe", "count": 1}]


def test_opening_only_what_the_ladder_pays_never_reaches_the_next_step(db, monkeypatch):
    """The whole loop, played: claim every step that is reached, open what it paid, repeat."""
    u = local_user(db)
    media(db, 40)
    real = pack_svc.open_pack
    credit(db, u, 3 * cfg.packs["standard"].base_cost, "dev_test")
    db.commit()
    for _ in range(3):
        real(db, u, "standard", random.Random(1), buy=True)
    today = date.today()
    given = 0
    for _ in range(20):
        status = retention.ladder_status(db, u, today)
        ready = [s["id"] for s in status["steps"] if s["reached"] and not s["claimed"] and s["kind"] == "packs"]
        if not ready:
            break
        for step in ready:
            for p in retention.claim_ladder(db, u, step, today)["packs"]:
                for _ in range(p["count"]):
                    real(db, u, p["pack"], random.Random(2), buy=False)
                    given += 1
    status = retention.ladder_status(db, u, today)
    assert given == 1 and status["packs_today"] == 3  # step 3 paid one pack, and that pack moved nothing


def test_tag_steps_count_paid_tags_and_removing_a_tag_uncounts_it(db):
    u = local_user(db)
    items = media(db, 12)
    for m in items:
        own(db, u, m, "normal")
    today = date.today()
    # typed tags: the tagging pause would leave the 8th to 10th quick tag unpaid, and only paid tags count
    tags = [organize.add_tag(db, u, m.id, "beach", typed=True)["tag"]["id"] for m in items[:5]]
    status = retention.ladder_status(db, u, today)
    assert status["tags_today"] == 5 and status["tags_possible"] is True
    assert [s["id"] for s in status["steps"] if s["reached"]] == ["tags-5"]
    organize.remove_tag(db, u, items[0].id, tags[0])
    assert retention.ladder_status(db, u, today)["tags_today"] == 4
    with pytest.raises(retention.StepNotClaimable):
        retention.claim_ladder(db, u, "tags-5", today)
    organize.add_tag(db, u, items[0].id, "beach", typed=True)
    assert retention.claim_ladder(db, u, "tags-5", today)["packs"] == [{"pack": "standard", "count": 1}]
    # removing and adding the same tags again moves nothing: the step is claimed, the coins are back where they were
    c = coins(db)
    for m, t in zip(items[:5], tags):
        organize.remove_tag(db, u, m.id, t)
        organize.add_tag(db, u, m.id, "beach", typed=True)
    assert coins(db) == c and retention.ladder_status(db, u, today)["claimable"] == 0


def test_the_ladder_endpoints(client):
    with SessionLocal() as db:
        u = local_user(db)
        opened(db, u, 3, day=date.today())
    ladder = client.get("/api/economy/ladder").json()
    assert ladder["packs_today"] == 3 and ladder["claimable"] == 1 and ladder["claimable_packs"] == [{"pack": "standard", "count": 1}]
    assert client.get("/api/economy/chase").json()["ladder"]["claimable"] == 1
    r = client.post("/api/economy/ladder/packs-3/claim")
    assert r.status_code == 200 and set(r.json()) == {"packs", "inventory", "coins", "ladder"}
    assert r.json()["packs"] == [{"pack": "standard", "count": 1}] and r.json()["inventory"]["standard"] == 1
    assert client.post("/api/economy/ladder/packs-3/claim").status_code == 409
    assert client.post("/api/economy/ladder/packs-6/claim").status_code == 409
    assert client.post("/api/economy/ladder/nope/claim").status_code == 404
    assert client.get("/api/economy/config").json()["ladder"]["steps"][0] == {
        "id": "packs-3", "kind": "packs", "target": 3, "reward": [{"pack": "standard", "count": 1}]}


# ================================================================ S1: the play log


def test_visits_and_time_in_front():
    gap, most = cfg.play.session_gap_minutes * 60, cfg.play.heartbeat_seconds * 2
    assert rt.heartbeat(None, 1000, gap, most) == rt.Beat(True, 0.0)  # the first sign of life
    assert rt.heartbeat(1000, 1030, gap, most) == rt.Beat(False, 30)  # 30 seconds later: 30 seconds in front
    assert rt.heartbeat(1000, 1000 + gap, gap, most) == rt.Beat(False, most)  # a slow page: at most two beats' worth
    assert rt.heartbeat(1000, 1001 + gap, gap, most) == rt.Beat(True, 0.0)  # too long: a new visit, no time
    assert rt.heartbeat(1000, 900, gap, most) == rt.Beat(True, 0.0)  # a clock set back


def test_heartbeats_make_sessions_and_minutes(db):
    u = local_user(db)
    t = noon(D, 9)
    for i in range(11):  # 5 minutes in front
        out = playlog.heartbeat(db, u, True, t + 30 * i)
    assert out == {"day": D.isoformat(), "sessions": 1, "seconds": 300, "heartbeat_seconds": 30, "welcome_back": False}
    for i in range(20):  # the page is hidden for 10 minutes: nothing counts
        playlog.heartbeat(db, u, False, t + 300 + 30 * i)
    back = t + 300 + 600
    assert playlog.heartbeat(db, u, True, back)["sessions"] == 2  # a second visit
    assert playlog.heartbeat(db, u, True, back + 30)["seconds"] == 330
    row = db.scalars(select(PlayDay)).one()
    assert (row.day, row.sessions, round(row.seconds)) == (D.isoformat(), 2, 330) and row.first_action_at is None


def test_a_visit_that_runs_past_midnight_counts_for_both_days(db):
    u = local_user(db)
    t = noon(D, 23, 59)
    for i in range(5):  # 23:59:00 to 00:01:00
        playlog.heartbeat(db, u, True, t + 30 * i)
    rows = {r.day: r for r in db.scalars(select(PlayDay))}
    nxt = (D + timedelta(days=1)).isoformat()
    assert set(rows) == {D.isoformat(), nxt}
    assert rows[D.isoformat()].sessions == 1 and rows[nxt].sessions == 1
    assert round(rows[D.isoformat()].seconds + rows[nxt].seconds) == 120


def test_the_server_writes_the_log_from_what_the_player_does(client):
    with SessionLocal() as db:
        u = local_user(db)
        items = media(db, 30)
        credit(db, u, 1000, "dev_test")
        db.commit()
    assert client.post("/api/economy/checkin").json()["checked_in"] is True
    assert client.post("/api/packs/free/claim").status_code == 200
    assert client.post("/api/packs/standard/open").status_code == 200  # the free one
    assert client.post("/api/packs/standard/open?buy=true").status_code == 200
    assert client.post("/api/packs/standard/open?buy=true").status_code == 200
    with SessionLocal() as db:
        u = local_user(db)
        rewards.grant_packs(db, u, [{"pack": "standard", "count": 1}], "goal")
        db.commit()
        # distinct: a card held in two treatments has two entries, and the test needs three different cards
        mine = db.scalars(select(CollectionEntry.media_id).distinct()).all()[:3]
    assert client.post("/api/packs/standard/open").json()["source"] == "goal"
    for m in mine:
        assert client.post(f"/api/media/{m}/tags", json={"name": "sea"}).status_code == 200
    assert client.post(f"/api/media/{mine[0]}/tags", json={"name": "sea"}).status_code == 200  # already there: not counted
    assert client.post("/api/tags/bulk", json={"media_ids": mine, "name": "sky"}).json()["applied"] == 3
    log = client.get("/api/play/log?days=7").json()
    today = log["days"][-1]
    assert len(log["days"]) == 7 and today["day"] == date.today().isoformat() == log["today"]
    assert today["packs"] == {"bought": 2, "free": 1, "reward": 1, "total": 4}
    assert today["tags"] == 6 and today["checked_in"] is True and today["played"] is True and today["sessions"] == 1
    assert today["first_action_at"] <= today["last_action_at"]
    assert all(not d["played"] and d["packs"]["total"] == 0 for d in log["days"][:-1])
    week = log["this_week"]
    assert (week["days_played"], week["packs"]["total"], week["tags"], week["checkins"]) == (1, 4, 6, 1)
    assert log["last_week"]["days_played"] == 0
    assert client.post("/api/play/heartbeat", json={"visible": True}).json()["sessions"] == 1


def test_the_log_sums_this_week_and_last_week(db):
    u = local_user(db)
    monday = D - timedelta(days=D.weekday())
    for d, packs, seconds in ((monday - timedelta(days=7), 4, 600), (monday - timedelta(days=1), 2, 300),
                              (monday, 5, 900), (D, 7, 1200), (monday - timedelta(days=8), 99, 9999)):
        db.add(PlayDay(user_id=u.id, day=d.isoformat(), sessions=2, seconds=seconds, packs_bought=packs, tags_added=3))
    db.commit()
    log = playlog.log(db, u, 3, D)
    assert [d["day"] for d in log["days"]] == [(D - timedelta(days=2)).isoformat(), (D - timedelta(days=1)).isoformat(), D.isoformat()]
    assert log["this_week"]["days_played"] == 2 and log["this_week"]["packs"]["total"] == 12 and log["this_week"]["minutes"] == 35
    assert log["this_week"]["from"] == monday.isoformat() and log["this_week"]["to"] == (monday + timedelta(days=6)).isoformat()
    assert log["last_week"]["days_played"] == 2 and log["last_week"]["packs"]["bought"] == 6 and log["last_week"]["sessions"] == 4


def test_a_game_reset_clears_the_log_and_keeps_the_notification_switches(client):
    client.post("/api/play/heartbeat", json={"visible": True})
    client.put("/api/settings/notifications", json={"offer": True})
    client.post("/api/economy/checkin")
    with SessionLocal() as db:
        assert db.scalars(select(PlayDay)).all()
    assert client.post("/api/account/reset", json={"confirm": "RESET"}).status_code == 200
    with SessionLocal() as db:
        assert db.scalars(select(PlayDay)).all() == []
        u = local_user(db)
        assert playlog.last_front(db, u) is None and (u.streak_days, u.streak_freezes) == (0, 0)
    assert client.get("/api/settings/notifications").json()["offer"] is True


# ================================================================ S6: welcome back


def test_the_welcome_back_window():
    day = 86400
    assert rt.welcome_back_due(cfg, None, 1000) is False  # never on the first visit
    assert rt.welcome_back_due(cfg, 0, cfg.play.away_days * day - 1) is False
    assert rt.welcome_back_due(cfg, 0, cfg.play.away_days * day) is True
    assert rt.away_days(0, 3.9 * day) == pytest.approx(3.9)


def test_welcome_back_is_returned_once_per_return(db):
    u = local_user(db)
    items = media(db, 8)
    own(db, u, items[0], "holo")
    own(db, u, items[1], "normal", 2)
    rewards.grant_packs(db, u, [{"pack": "deluxe", "count": 2}], "goal")
    db.commit()
    t0 = noon(D, 10)
    assert playlog.welcome_back(db, u, t0) == {"show": False, "away_days_needed": cfg.play.away_days}
    playlog.heartbeat(db, u, True, t0)
    assert playlog.welcome_back(db, u, t0 + 2 * 86400)["show"] is False  # two days: not long enough
    back = t0 + 5 * 86400 + 3600
    first = playlog.welcome_back(db, u, back)  # the page asks before its first heartbeat
    assert first["show"] is True and first["away_days"] == 5
    assert first["since"] == datetime.fromtimestamp(t0, tz=timezone.utc).isoformat()
    assert first["sealed_packs"]["deluxe"] == 2 and first["sealed_total"] == 2
    assert first["value_now"] > 0 and first["value_then"] > 0 and first["value_coins"] == first["value_now"] - first["value_then"]
    assert first["top_cards"][0]["media_id"] == items[0].id and first["top_cards"][0]["treatment"] == "holo"
    assert {"then", "now", "change", "title", "code", "treatment_name", "thumb_url"} <= set(first["top_cards"][0])
    assert set(first["claimable"]) == {"milestones", "goals", "mastery_levels", "sets", "ladder", "total"}
    assert first["streak"]["streak_pending"] is not None and "offer" in first and first["free_packs"] >= 0
    # heartbeats and reloads: still the same return
    playlog.heartbeat(db, u, True, back + 30)
    again = playlog.welcome_back(db, u, back + 60)
    assert again["show"] is True and again["away_days"] == 5 and again["since"] == first["since"]
    assert playlog.ack_welcome_back(db, u) is True
    assert playlog.welcome_back(db, u, back + 90)["show"] is False  # shown: not on the next page load
    assert playlog.ack_welcome_back(db, u) is False


def test_a_heartbeat_that_arrives_first_still_leaves_the_summary_due(db):
    u = local_user(db)
    t0 = noon(D, 10)
    playlog.heartbeat(db, u, True, t0)
    back = t0 + 4 * 86400
    assert playlog.heartbeat(db, u, True, back)["welcome_back"] is True  # the return is noted here
    assert playlog.welcome_back(db, u, back + 5)["away_days"] == 4


def test_welcome_back_endpoints(client):
    assert client.get("/api/play/welcome-back").json()["show"] is False
    with SessionLocal() as db:
        u = local_user(db)
        db.merge(AppState(key=f"play_last:{u.id}", value=json.dumps({"front": datetime.now().timestamp() - 10 * 86400})))
        db.commit()
    r = client.get("/api/play/welcome-back").json()
    assert r["show"] is True and r["away_days"] == 10 and r["top_cards"] == [] and r["value_now"] == 0
    assert client.get("/api/play/welcome-back").json()["show"] is True
    assert client.post("/api/play/welcome-back/ack").json() == {"acknowledged": True}
    assert client.get("/api/play/welcome-back").json()["show"] is False


# ================================================================ S4: what to announce


def test_notification_switches_are_off_until_switched_on(client):
    assert client.get("/api/settings/notifications").json() == dict.fromkeys(rt.ANNOUNCE_KINDS, False)
    r = client.put("/api/settings/notifications", json={"free_pack": True, "streak": True})
    assert r.status_code == 200 and r.json() == {"free_pack": True, "offer": False, "streak": True, "deal": False, "rush": False}
    assert client.put("/api/settings/notifications", json={"streak": False}).json()["free_pack"] is True  # the others stay
    assert client.put("/api/settings/notifications", json={"lottery": True}).status_code == 422
    assert client.put("/api/settings/notifications", json={"offer": "maybe"}).status_code == 422


def test_announcements_have_stable_ids_and_the_players_switches(db):
    u = local_user(db)
    media(db, 10)
    t0 = mk.tick_start(cfg, 300_000) + 60
    day = datetime.fromtimestamp(t0).date()
    pack_svc.free_pack_status(db, u, day, t0)  # the timer starts
    u.streak_days, u.last_active_day = 5, (day - timedelta(days=1)).isoformat()
    db.commit()
    now = t0 + cfg.market.tick_hours * 3600
    day = datetime.fromtimestamp(now).date()
    u.last_active_day = (day - timedelta(days=1)).isoformat()
    db.commit()
    retention.set_notify(db, {"streak": True})
    a = retention.announcements(db, u, now, day)
    b = retention.announcements(db, u, now + 120, day)
    assert [i["id"] for i in a["items"]] == [i["id"] for i in b["items"]]  # asked again: the same things, the same ids
    assert len({i["id"] for i in a["items"]}) == len(a["items"])
    assert {i["kind"] for i in a["items"]} <= set(rt.ANNOUNCE_KINDS)
    assert all({"id", "kind", "title", "text", "at", "until", "href", "notify"} == set(i) for i in a["items"])
    by_kind = {}
    for i in a["items"]:
        by_kind.setdefault(i["kind"], []).append(i)
    assert {"free_pack", "streak", "deal", "rush"} <= set(by_kind)
    assert all(i["notify"] is True for i in by_kind["streak"]) and all(i["notify"] is False for i in by_kind["free_pack"])
    assert a["settings"]["streak"] is True
    # the free packs: today's (check in first), the timed one that arrived, and the next one, ahead
    free = {i["id"]: i for i in by_kind["free_pack"]}
    tick = mk.tick_of(cfg, now)
    assert set(free) == {f"free_pack:daily:{day.isoformat()}", f"free_pack:timed:{tick}", f"free_pack:timed:{tick + 1}"}
    assert free[f"free_pack:timed:{tick + 1}"]["at"] > a["now"] >= free[f"free_pack:timed:{tick}"]["at"]
    # the streak warning is for 18:00 local time, until midnight
    warn = by_kind["streak"][0]
    assert warn["id"] == f"streak:{day.isoformat()}"
    assert datetime.fromisoformat(warn["at"]).astimezone().hour == cfg.streak.warn_hour
    # once checked in, there is nothing to warn about, and the daily pack is "ready"
    rewards.daily_checkin(db, u, day)
    db.commit()
    c = retention.announcements(db, u, now, day)
    assert not [i for i in c["items"] if i["kind"] == "streak"]
    assert [i["title"] for i in c["items"] if i["id"] == f"free_pack:daily:{day.isoformat()}"] == ["Your free pack is ready"]


def test_the_announcements_endpoint(client):
    r = client.get("/api/play/announcements").json()
    assert set(r) == {"now", "items", "settings"} and r["settings"] == dict.fromkeys(rt.ANNOUNCE_KINDS, False)
    assert all(i["notify"] is False for i in r["items"])


# ================================================================ S7: what a pack does for versions


def pool_of(n: int, owned: int, extra: dict | None = None) -> list:
    return [gp.PoolItem(i, False, owned={"normal": 1, **(extra or {})} if i < owned else {}, weight=1.0 + i % 5)
            for i in range(n)]


def rolled_versions(pack, pool, packs: int = 6000, seed: int = 3) -> float:
    """The same number by rolling packs: the average count of pulls that fill an empty version slot."""
    rng = random.Random(seed)
    total = 0
    for _ in range(packs):
        held = {p.media_id: dict(p.owned) for p in pool}
        for pull in gp.roll_pack(cfg, pack, pool, 0.0, rng):
            total += eco.pull_flags(cfg, held[pull.media_id], pull.treatment)["fills_slot"]
    return total / packs


def test_expected_versions_in_a_fresh_and_in_a_full_library():
    for pack in cfg.packs.values():
        odds = eco.slot_weights(cfg, pack, 0.0)
        share = sum(w for t, w in odds if t != "normal") / sum(w for _, w in odds)
        assert gp.expected_versions(cfg, pack, pool_of(500, 0)) == pytest.approx(pack.size * share)  # nothing owned: every rare roll fills
    full = [gp.PoolItem(i, True, owned={"normal": 1, "foil": 1, "holo": 1, "special": 1}) for i in range(50)]
    assert gp.expected_versions(cfg, cfg.packs["premium"], full) == 0.0
    assert gp.expected_versions(cfg, cfg.packs["premium"], []) == 0.0
    one_left = [gp.PoolItem(0, True, owned={"normal": 1, "foil": 1, "holo": 1}), *full[1:]]
    assert 0 < gp.expected_versions(cfg, cfg.packs["premium"], one_left) <= 1.0  # never more than is still empty


@pytest.mark.parametrize("owned,extra", [(0, None), (120, None), (300, {"foil": 1}), (400, {"foil": 1, "holo": 1})])
def test_expected_versions_agree_with_rolled_packs(owned, extra):
    pool = pool_of(400, owned, extra)
    for pack in cfg.packs.values():
        expected = gp.expected_versions(cfg, pack, pool)
        assert rolled_versions(pack, pool) == pytest.approx(expected, rel=0.08, abs=0.02), (pack.id, owned)


def test_the_wallet_says_what_each_pack_does_for_versions(client):
    with SessionLocal() as db:
        u = local_user(db)
        items = media(db, 300)
        for m in items[:150]:
            own(db, u, m, "foil")
    v = client.get("/api/economy/wallet").json()["pack_versions"]
    assert set(v) == set(cfg.packs)
    assert v["standard"] < v["deluxe"] < v["premium"]  # twice the odds, then ten cards at three times
    assert v["deluxe"] == pytest.approx(2 * v["standard"], rel=0.2)
    with SessionLocal() as db:
        fresh = pack_svc.pack_versions(db, local_user(db))
    assert fresh == v


# ================================================================ S8: the exact distance


@pytest.mark.parametrize("cards", [7, 33, 100, 333])
def test_versions_needed_is_exactly_the_distance_to_the_next_milestone(db, cards):
    u = local_user(db)
    items = media(db, cards)
    nxt = rewards.next_milestone(db, u)
    need = nxt["versions_needed"]
    assert nxt["cards"] == cards and need >= 1
    slots = [(m, t) for m in items for t in ("foil", "holo", "special")]
    for m, t in slots[: need - 1]:
        db.add(CollectionEntry(user_id=u.id, media_id=m.id, treatment=t, copies=1))
    db.commit()
    assert rewards.note_milestones(db, u) == []  # one short: not reached
    assert rewards.next_milestone(db, u)["versions_needed"] == 1 and rewards.next_milestone(db, u)["at"] == nxt["at"]
    m, t = slots[need - 1]
    db.add(CollectionEntry(user_id=u.id, media_id=m.id, treatment=t, copies=1))
    db.commit()
    assert [x["at"] for x in rewards.note_milestones(db, u)][0] == nxt["at"]  # exactly that many reach it


def test_the_next_goal_names_the_distance_when_it_is_a_milestone(client):
    with SessionLocal() as db:
        media(db, 100)
    o = client.get("/api/economy/chase").json()
    assert o["milestones"]["next"]["versions_needed"] == 3 and o["milestones"]["next"]["at"] == 0.01
    w = client.get("/api/economy/wallet").json()
    assert w["next_milestone"]["versions_needed"] == 3 and w["next_milestone"]["cards"] == 100
    if o["next"] and o["next"]["kind"] == "milestone":
        assert o["next"]["versions_needed"] == 3 and o["next"]["at"] == 0.01


# ================================================================ D2: a review pays no coins


def test_a_review_pays_nothing_and_still_counts_for_the_goals(client):
    with SessionLocal() as db:
        u = local_user(db)
        m = media(db, 3)[0]
        own(db, u, m, "normal")
        organize.add_tag(db, u, m.id, "beach")
        db.add(CollectionEntry(user_id=u.id, media_id=m.id, treatment="holo", copies=1,
                               first_pulled_at=datetime.now(timezone.utc) + timedelta(seconds=5)))
        db.commit()
        before, mid = u.coins, m.id
    assert cfg.tagging.upgrade_review == 0 and client.get("/api/economy/config").json()["review_pays"] is False
    card = client.get(f"/api/media/{mid}").json()
    assert card["review_available"] is True and card["review_reward"] is None  # no bonus to name
    r = client.post(f"/api/media/{mid}/review").json()
    assert r["reviewed"] is True and r["coins_awarded"] == 0 and r["coins"] == before
    assert r["card"]["review_available"] is False
    assert client.post(f"/api/media/{mid}/review").json()["reviewed"] is False  # once
    with SessionLocal() as db:
        u = local_user(db)
        row = db.scalars(select(Transaction).where(Transaction.reason == "review")).one()
        assert row.amount == 0 and row.dedupe_key == f"review:{mid}:holo"
        assert chase.day_counters(db, u, date.today()).reviews == 1  # the review goals still move
    assert all(t["reason"] != "review" for t in client.get("/api/economy/transactions").json())  # not a coin change


# ================================================================ F4: the coin history's names


def test_every_reason_has_a_plain_name_and_only_live_ones_are_filters(client):
    with SessionLocal() as db:
        u = local_user(db)
        for reason, amount in (("tag", 30), ("streak", 20), ("review", 25), ("milestone", 50), ("sell", 12),
                               ("odd_thing", 1), ("goal", 0)):
            if amount:
                credit(db, u, amount, reason)
        rewards.mark_claimed(db, u, "goal", dedupe_key="goal:x")  # a pack reward: amount 0, never listed
        db.commit()
    rows = client.get("/api/economy/transactions?limit=50").json()
    labels = {t["reason"]: t["label"] for t in rows}
    assert labels["tag"] == "Tagging" and labels["starting_grant"] == "Welcome coins"
    assert "before v0.9.0" in labels["streak"] and "before v0.10.0" in labels["review"]  # old rows keep a true name
    assert labels["odd_thing"] == "Odd thing" and "goal" not in labels
    reasons = client.get("/api/economy/transactions/reasons").json()
    assert {r["reason"] for r in reasons["filters"]} == {"starting_grant", "tag", "sell"}
    assert {r["reason"] for r in reasons["old"]} == {"streak", "review", "milestone", "odd_thing"}
    assert all(r["active"] for r in reasons["filters"]) and not any(r["active"] for r in reasons["old"])
    only = client.get("/api/economy/transactions?reason=tag").json()
    assert [t["reason"] for t in only] == ["tag"] and only[0]["amount"] == 30
    acct = client.get("/api/account").json()["by_reason"]
    assert all(r["total"] != 0 and r["label"] == ledger.label(r["reason"]) for r in acct)  # no "+0" rows


def test_the_live_reasons_follow_the_config():
    assert "review" not in ledger.active_reasons(cfg) and "upgrade_attempt" not in ledger.active_reasons(cfg)
    on = cfg.model_copy(deep=True)
    on.tagging.upgrade_review, on.upgrades.enabled = 25, True
    assert {"review", "upgrade_attempt"} <= ledger.active_reasons(on)
    assert set(ledger.ALWAYS_ACTIVE) <= set(ledger.LABELS)


# ================================================================ F5: a strict config


def test_unused_settings_are_gone_and_unknown_keys_are_refused():
    with CONFIG_PATH.open("rb") as f:
        raw = tomllib.load(f)
    assert "selling" not in raw and all("value" not in t for t in raw["treatments"].values())
    assert set(raw["duplicates"]) == {"early_chance", "late_chance", "curve"} and "unowned_factor" not in raw["tagging"]
    for path in (("selling",), ("treatments", "foil", "value"), ("duplicates", "convert_rate"), ("tagging", "typo_key"),
                 ("ladder", "bonus"), ("streak", "cap")):
        bad = json.loads(json.dumps(raw))
        node = bad
        for k in path[:-1]:
            node = node[k]
        node[path[-1]] = 1
        with pytest.raises(ValueError):
            EconomyConfig.model_validate(bad)
    bad = json.loads(json.dumps(raw))
    bad["ladder"]["steps"][0]["reward"]["pack"] = "golden"
    with pytest.raises(ValueError, match="unknown pack"):
        EconomyConfig.model_validate(bad)
    bad = json.loads(json.dumps(raw))
    bad["streak"]["rewards"][0]["pack"] = "golden"
    with pytest.raises(ValueError, match="unknown pack"):
        EconomyConfig.model_validate(bad)


# ================================================================ F6: old thumbnails


def test_only_thumbnails_no_card_can_ask_for_are_deleted(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    present, hidden, stranger = "a" * 64, "b" * 64, "c" * 64

    def put(path, age: float = 0.0):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * 10)
        if age:
            import os

            os.utime(path, (1_000_000 - age, 1_000_000 - age))
        return path

    keep_present = put(thumbs.thumb_path(present))
    keep_hidden = put(thumbs.thumb_path(hidden))  # its file is missing: the card is only hidden, the thumbnail stays
    gone = put(thumbs.thumb_path(stranger))  # no card on record
    old_size = put(thumbs.thumb_path(present).with_name(f"{present}-360.webp"))  # another size: never read again
    dead_tmp = put(keep_present.with_name(keep_present.name + ".abc.tmp"), age=7200)
    live_tmp = put(keep_hidden.with_name(keep_hidden.name + ".def.tmp"), age=10)
    other = put(tmp_path / "thumbs" / "aa" / "notes.txt")
    out = thumbs.sweep({present, hidden}, now=1_000_000)
    assert out == {"deleted": 3, "bytes": 30}
    assert keep_present.exists() and keep_hidden.exists() and live_tmp.exists() and other.exists()
    assert not gone.exists() and not old_size.exists() and not dead_tmp.exists()
    assert not gone.parent.exists()  # the emptied folder went with it
    assert thumbs.sweep({present, hidden}, now=1_000_000) == {"deleted": 0, "bytes": 0}


def test_a_scan_keeps_the_thumbnail_of_a_card_whose_file_went_missing(tmp_path, monkeypatch):
    from app.services import scanner
    from tests.test_scanner import make_png

    folder = tmp_path / "media"
    folder.mkdir()
    monkeypatch.setattr(settings, "media_dir", folder)
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    a, b = make_png(folder / "a.png", (10, 20, 30)), make_png(folder / "b.png", (40, 50, 60))
    scanner.full_scan(folder)
    with SessionLocal() as db:
        cards = {Path(m.path).name: m for m in db.scalars(select(MediaItem))}
        shas = {name: m.sha256 for name, m in cards.items()}
        for name, m in cards.items():
            assert thumbs.ensure_thumb(folder / name, m.sha256) is not None
    stray = thumbs.thumb_path("f" * 64)
    stray.parent.mkdir(parents=True, exist_ok=True)
    stray.write_bytes(b"old")
    b.unlink()  # the file goes: the card is hidden, not deleted
    report = scanner.full_scan(folder)
    assert report["missing"] == 1
    assert all(thumbs.thumb_path(s).exists() for s in shas.values())  # both stay, the hidden card's too
    assert not stray.exists()


# ================================================================ S9: the simulator plays the new rules


def test_the_simulator_plays_the_timed_pack_the_streak_and_the_ladder():
    from tools import simulate as sim

    res = sim.simulate(cfg, 300, "regular", "seller", days=35, seed=3)
    last = res.days[-1]
    assert last.packs == last.bought + last.free_packs + last.reward_opened
    # target 1: coins come only from scanning, tagging and market sales (a review pays nothing)
    assert set(last.earned) == set(sim.SOURCES) and last.earned["review"] == 0
    assert cfg.starting_coins + sum(last.earned.values()) - last.spent_packs - last.spent_upgrades == last.coins
    assert last.reward_by["streak"] == 6  # a Deluxe on days 7, 14, 21, 28, 35 and a Premium on day 30
    # one visit a day: the daily pack, and the two timed packs that waited (four updates passed, two are kept)
    assert res.extras["timed_packs"] == 2 * 34 and last.free_packs == 35 + 2 * 34
    most = sum(rt.ladder_most(cfg).values())
    days = [None, *res.days]
    assert all(b.reward_by["ladder"] - (a.reward_by["ladder"] if a else 0) <= most for a, b in zip(days, days[1:]))
    assert last.reward_by["ladder"] > 35  # and it is played: more than a step a day


def test_with_the_v090_rules_the_simulator_plays_v090():
    from tools import simulate as sim

    old = sim.config_with(list(sim.V090_RULES))
    res = sim.simulate(old, 300, "regular", "seller", days=20, seed=3)
    last = res.days[-1]
    assert last.reward_by["streak"] == last.reward_by["ladder"] == 0 and res.extras["timed_packs"] == 0
    assert last.free_packs == 20 and last.earned["review"] > 0


def test_in_the_simulator_rewards_alone_never_buy_a_pack():
    """Target 2, played: a player without coins who never tags gets free packs, streak packs and
    what the ladder pays for opening them. No coin comes of it, so nothing is ever bought, and
    the ladder's own packs do not carry it up its steps."""
    from tools import simulate as sim

    broke = sim.config_with(["starting_coins=0"])
    idle = sim.Archetype("idle", 30, 1, 0, ladder_tags=False)  # never tags, not for the ladder either
    res = sim.Sim(broke, 400, idle, "hoarder", seed=2, new_media=0, days=40).run(40)
    last = res.days[-1]
    assert sum(last.earned.values()) == 0 and last.coins == 0 and last.bought == 0
    days = [None, *res.days]
    per_day = [b.reward_by["ladder"] - (a.reward_by["ladder"] if a else 0) for a, b in zip(days, days[1:])]
    assert max(per_day) <= 2  # 3 free packs reach step 3; a streak or level pack on top may reach step 6; never 10
    assert (res.days[-1].packs - res.days[-21].packs) / 20 < 6


def test_a_player_who_skips_days_uses_freezes_and_breaks_the_streak():
    from tools import simulate as sim

    flaky = sim.Archetype("flaky", 30, 1, 3, miss=0.2)
    res = sim.Sim(cfg, 300, flaky, "seller", seed=4, days=120).run(120)
    x = res.extras
    assert x["days_missed"] > 10 and x["freezes_used"] > 0 and x["streak_breaks"] > 0
    assert sum(1 for d in res.days if not d.present) == x["days_missed"]
    absent = [(a, b) for a, b in zip(res.days, res.days[1:]) if not b.present]
    assert all(a.packs == b.packs and a.coins == b.coins for a, b in absent)  # nothing happens on a skipped day
