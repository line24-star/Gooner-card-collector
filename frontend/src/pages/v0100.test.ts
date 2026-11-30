/**
 * v0.10.0, the screens: the timed free pack, the streak, the day's ladder, reaching the player,
 * welcome back, the play record, what a pack does for versions, the exact distance, and the
 * defects F2 to F4. Everything that decides or words something is a pure function, tested here.
 * Numbers are compared through toLocaleString(): the machine's locale decides their separators.
 */

import { describe, expect, it } from 'vitest'
import { dotIcon, dueItems, heartbeatMs, heartbeatRuns, loadShown, nextDueIn, nextPollIn, pageInFront, pickNotifications, POLL_MS, saveShown, DUE_GRACE_MS } from '../app/reach.ts'
import { composeTitle } from '../app/router.ts'
import { streakPanelHTML } from '../app/streak.ts'
import { reasonLabel } from '../data/accountApi.ts'
import type { Announcement, Ladder, LadderStep, PlayDay, PlayLog, WelcomeBack } from '../data/retentionApi.ts'
import { freePackFromApi, outcomeFromApi, streakFromApi } from '../data/store.ts'
import type { FreePack, Streak } from '../data/types.ts'
import { TOURS } from '../help/tours.ts'
import { primaryAction } from '../packs/opening.ts'
import { warningIsNew } from '../ui/configWarning.ts'
import { anyOn, notifyStatusText, NOTIFY_LABELS, permissionVerdict } from '../ui/notifySwitches.ts'
import {
  checkedInText, dayShade, dayText, everyText, flameLabel, freeClaimedText, freePackLine, freeReadyText, freezesText, inDaysText, ladderClaimLine,
  ladderLine, MISSED_DAY_RULE, nextStep, packVersionsText, pendingText, playSumText, stepState, streakLines, tagsBlockedText, trackText, versionsToText,
} from '../ui/retentionText.ts'
import { priceChartPanelHTML } from '../ui/priceChart.ts'
import { checkInText, freeClockHTML, freezesHTML, milestonesHTML, nextGoalText } from './chase.ts'
import { dayRows, priceFactor, priceToday } from './inspect.ts'
import { ladderHint, ladderHTML } from './ladder.ts'
import { playHTML, statsPctText, streakTileText } from './stats.ts'
import { awayText, valueLine, waitingLines, welcomeAction, welcomeHTML } from './welcomeBack.ts'

const STD = [{ pack: 'standard', count: 1 }]
const DLX = [{ pack: 'deluxe', count: 1 }]
const NEXT = '2026-11-25T18:00:00+00:00'

// ---------------------------------------------------------------- S2: the timed free pack

describe('S2: the free packs', () => {
  const timed = { pack: 'standard', waiting: 0, cap: 2, everyHours: 6, nextAt: NEXT as string | null }
  const base: FreePack = { pack: 'standard', available: false, claimedToday: false, needsCheckin: false, count: 0, dailyAvailable: false, timed }

  it('says how many wait, what the next claim gives and when the next one arrives', () => {
    expect(freePackLine({ ...base, count: 1, available: true, timed: { ...timed, waiting: 1 } })).toEqual({
      title: 'A free pack is ready', note: 'Next claim: 1 Standard pack.', clock: { before: 'Another arrives in', at: NEXT },
    })
    expect(freePackLine({ ...base, count: 3, pack: 'deluxe', timed: { ...timed, waiting: 2, nextAt: null } })).toEqual({
      title: '3 free packs are ready', note: 'Next claim: 1 Deluxe pack.', clock: { before: 'No more arrive while 2 wait', at: null },
    })
  })
  it('with none to claim it names the next one and its clock, never an empty state', () => {
    const none = freePackLine(base)!
    expect(none.title).toBe('The next free pack')
    expect(none.note).toBe('One with every price update (6 hours), at most 2 wait.')
    expect(none.clock).toEqual({ before: 'One arrives in', at: NEXT })
    expect(freePackLine({ ...base, needsCheckin: true })).toMatchObject({ title: 'Free pack: check in first', note: "Then claim today's Standard pack." })
  })
  it('every state has the same three lines, so a claim does not change the tile', () => {
    for (const f of [base, { ...base, count: 1 }, { ...base, count: 3, timed: { ...timed, waiting: 2, nextAt: null } }, { ...base, needsCheckin: true }]) {
      const line = freePackLine(f)!
      expect(line.title && line.note && line.clock.before).toBeTruthy()
      expect(freeClockHTML(line)).toContain('free-clock')
    }
    expect(freeClockHTML(freePackLine(base)!)).toContain(`data-countdown="${NEXT}"`)
    expect(freeClockHTML(freePackLine({ ...base, count: 2, timed: { ...timed, waiting: 2, nextAt: null } })!)).not.toContain('data-countdown')
  })
  it('no free pack in the game: no tile', () => {
    expect(freePackLine({ ...base, pack: null, timed: { ...timed, pack: null } })).toBeNull()
  })
  it('the short forms', () => {
    expect(freeReadyText(0)).toBe('')
    expect(freeReadyText(1)).toBe('1 free pack ready')
    expect(freeReadyText(2)).toBe('2 free packs ready')
    expect(freeClaimedText('standard', 0)).toBe('1 Standard pack is in your packs, sealed')
    expect(freeClaimedText('deluxe', 2)).toBe('1 Deluxe pack is in your packs, sealed · 2 more free packs to claim')
    expect(everyText(6)).toBe('6 hours')
    expect(everyText(1)).toBe('1 hour')
    expect(everyText(1.5)).toBe('90 minutes')
  })
  it('reads the wallet, a claim and an older server the same way', () => {
    const f = freePackFromApi({ pack: 'standard', available: true, claimed_today: false, needs_checkin: false, daily_available: true, count: 3,
      timed: { pack: 'standard', waiting: 2, cap: 2, every_hours: 6, next_at: null } })
    expect(f).toMatchObject({ count: 3, available: true, dailyAvailable: true, timed: { waiting: 2, cap: 2, nextAt: null, everyHours: 6 } })
    // before v0.10.0 there was no count: an available pack is one pack
    expect(freePackFromApi({ pack: 'standard', available: true }).count).toBe(1)
    expect(freePackFromApi(undefined)).toMatchObject({ pack: null, count: 0, available: false })
  })
  it("the pack overlay's last-resort button counts them", () => {
    const o = { remaining: 0, sealed: 0, coins: 0, price: 100 }
    expect(primaryAction({ ...o, freeReady: true, freeCount: 1 })).toEqual({ kind: 'free', label: 'Claim your free pack' })
    expect(primaryAction({ ...o, freeReady: true, freeCount: 2 })).toEqual({ kind: 'free', label: 'Claim a free pack · 2 ready' })
    expect(primaryAction({ ...o, freeReady: false, freeCount: 0 }).kind).toBe('earn')
    expect(primaryAction({ ...o, sealed: 1, freeReady: true, freeCount: 2 }).kind).toBe('another') // opening still goes first
  })
})

// ---------------------------------------------------------------- S3: the streak

describe('S3: the streak', () => {
  const streak: Streak = {
    freezes: 1, maxFreezes: 2, freezeEvery: 7, checkedInToday: false, atRisk: false,
    nextReward: { atDay: 7, inDays: 3, reward: DLX }, pending: null, dailyPack: 'deluxe', dailyPackFrom: 7, warnHour: 18,
  }

  it('the flame says the day, and why when it is at risk', () => {
    expect(flameLabel(4, { atRisk: false, checkedInToday: true })).toBe('Day 4 of your streak')
    expect(flameLabel(4, { atRisk: false, checkedInToday: false })).toBe("Day 4 of your streak · today's check-in is still open")
    expect(flameLabel(0, { atRisk: false, checkedInToday: false })).toBe('No streak yet: check in today to start one')
    const risk = flameLabel(11, { atRisk: true, checkedInToday: false })
    expect(risk).toContain("today's check-in is missing")
    expect(risk).toContain(MISSED_DAY_RULE)
  })
  it('counts the days to the next reward in check-ins still to do', () => {
    expect(inDaysText(3, true)).toBe('in 3 days')
    expect(inDaysText(1, true)).toBe('tomorrow')
    expect(inDaysText(1, false)).toBe("with today's check-in")
    expect(inDaysText(3, false)).toBe("in 3 check-ins, today's included")
  })
  it('the panel: the next reward, the freezes, what a missed day costs', () => {
    const lines = streakLines(4, streak)
    expect(lines[0]).toBe("Today's check-in is still open.")
    expect(lines[1]).toBe("Next streak reward: 1 Deluxe pack on day 7, in 3 check-ins, today's included.")
    expect(lines[2]).toBe("From day 7 on, the day's free pack is a Deluxe pack.")
    expect(lines[3]).toBe('A freeze covers one missed day; without one the streak is halved. You earn a freeze every 7 days and hold at most 2.')
    expect(streakLines(9, { ...streak, checkedInToday: true })[0]).toBe('Checked in today.')
    expect(streakLines(9, { ...streak, checkedInToday: true })[2]).toContain('yours is')
    expect(streakLines(11, { ...streak, atRisk: true })[0]).toBe("Today's check-in is missing. Check in before midnight to keep day 11.")
    const html = streakPanelHTML(4, streak, true)
    expect(html).toContain('Day 4 of your streak')
    expect(html).toContain('Check in on Home')
    expect(streakPanelHTML(4, { ...streak, checkedInToday: true }, false)).not.toContain('Check in on Home')
  })
  it('freezes are small icons with a name: one filled per freeze held, at most two', () => {
    expect(freezesText({ freezes: 1, maxFreezes: 2 })).toBe('1 of 2 freezes held')
    const html = freezesHTML({ freezes: 1, maxFreezes: 2 })
    expect(html.match(/class="freeze( is-held)?"/g)).toHaveLength(2)
    expect(html.match(/is-held/g)).toHaveLength(1)
    expect(html).toContain('aria-label="1 of 2 freezes held"')
    expect(freezesHTML({ freezes: 5, maxFreezes: 2 }).match(/is-held/g)).toHaveLength(2)
  })
  it('the check-in tile says what today does: a reward, a freeze earned, a freeze used, a streak that dropped', () => {
    const p = { streakDays: 7, freezeUsed: 0, brokenFrom: null, freezeEarned: true, reward: DLX }
    expect(pendingText(p, 6)).toBe('Day 7 of your streak · pays 1 Deluxe pack · earns a freeze')
    expect(pendingText({ ...p, streakDays: 12, freezeUsed: 1, freezeEarned: false, reward: [] }, 11)).toBe('A freeze covers the day you missed: day 12 of your streak')
    expect(pendingText({ ...p, streakDays: 13, freezeUsed: 2, freezeEarned: false, reward: [] }, 11)).toBe('2 freezes cover the days you missed: day 13 of your streak')
    expect(pendingText({ ...p, streakDays: 6, brokenFrom: 11, freezeEarned: false, reward: [] }, 11)).toBe('Your streak dropped from 11 to 6: a missed day without a freeze halves it')
    expect(pendingText({ ...p, streakDays: 1, freezeEarned: false, reward: [] }, 0)).toBe('Starts your streak')
    expect(checkInText({ canCheckIn: true, streakDays: 11, streak: { pending: { ...p, streakDays: 6, brokenFrom: 11, freezeEarned: false, reward: [] }, nextReward: null, checkedInToday: false } }).note)
      .toBe('Your streak dropped from 11 to 6: a missed day without a freeze halves it')
    // after the check-in: the day, and the next streak reward
    expect(checkInText({ canCheckIn: false, streakDays: 4, streak: { pending: null, nextReward: { atDay: 7, inDays: 3, reward: DLX }, checkedInToday: true } }))
      .toEqual({ title: 'Day 4 of your streak', note: 'Next streak reward in 3 days: 1 Deluxe pack' })
  })
  it('after the check-in one line says what happened', () => {
    expect(checkedInText({ streakDays: 3, freezeUsed: 0, brokenFrom: null, freezeEarned: false, reward: [] })).toBe('Day 3 of your streak · your free pack is ready')
    expect(checkedInText({ streakDays: 7, freezeUsed: 0, brokenFrom: null, freezeEarned: true, reward: DLX }))
      .toBe('Day 7 of your streak · streak reward: +1 Deluxe pack, in your packs · you earned a freeze · your free pack is ready')
    expect(checkedInText({ streakDays: 12, freezeUsed: 1, brokenFrom: null, freezeEarned: false, reward: [] })).toContain('A freeze covered the day you missed: day 12')
    expect(checkedInText({ streakDays: 6, freezeUsed: 0, brokenFrom: 11, freezeEarned: false, reward: [] })).toContain('Your streak dropped from 11 to 6')
  })
  it('reads the streak fields of the wallet', () => {
    const s = streakFromApi({ freezes: 2, max_freezes: 2, freeze_every: 7, checked_in_today: false, streak_at_risk: true,
      next_streak_reward: { at_day: 14, in_days: 3, reward: DLX },
      streak_pending: { streak_days: 12, freeze_used: 1, streak_broken_from: null, freeze_earned: false, reward: [] }, daily_pack: 'deluxe', daily_pack_from: 7, warn_hour: 18 })
    expect(s).toMatchObject({ freezes: 2, atRisk: true, checkedInToday: false, nextReward: { atDay: 14, inDays: 3 }, pending: { streakDays: 12, freezeUsed: 1, brokenFrom: null } })
    expect(outcomeFromApi(null)).toBeNull()
    expect(streakFromApi({}).pending).toBeNull()
  })
  it('the Stats tile', () => {
    expect(streakTileText({ canCheckIn: true, streak })).toBe("Check in on Home to unlock your free pack · 1 Deluxe pack in 3 check-ins, today's included · 1 of 2 freezes held")
    expect(streakTileText({ canCheckIn: false, streak: { ...streak, checkedInToday: true } })).toBe('1 Deluxe pack in 3 days · 1 of 2 freezes held')
    expect(streakTileText({ canCheckIn: true, streak: { ...streak, atRisk: true } })).toMatch(/^At risk: today's check-in is missing/)
  })
})

// ---------------------------------------------------------------- S5: the ladder

function ladder(packs: number, tags: number, claimed: string[] = [], tagsPossible = true): Ladder {
  const defs: [string, LadderStep['kind'], number, typeof STD][] = [
    ['packs-3', 'packs', 3, STD], ['packs-6', 'packs', 6, STD], ['packs-10', 'packs', 10, STD], ['packs-15', 'packs', 15, DLX],
    ['tags-5', 'tags', 5, STD], ['tags-15', 'tags', 15, STD], ['tags-40', 'tags', 40, DLX],
  ]
  const steps: LadderStep[] = defs.map(([id, kind, target, reward]) => {
    const progress = Math.min(target, kind === 'packs' ? packs : tags)
    return { id, kind, target, progress, reward, reached: progress >= target, claimed: claimed.includes(id) }
  })
  const open = steps.filter((s) => s.reached && !s.claimed)
  return {
    day: '2026-11-25', ends_at: '2026-11-25T23:00:00+00:00', packs_today: packs, tags_today: tags, steps,
    claimable: open.length, claimable_packs: open.length ? [{ pack: 'standard', count: open.length }] : [], tags_possible: tagsPossible,
  }
}

describe('S5: the ladder of the day', () => {
  it('names the next step and its distance, for both tracks', () => {
    const l = ladder(1, 2)
    expect(ladderLine(l, 'packs')).toBe('2 more packs today: 1 Standard pack')
    expect(ladderLine(l, 'tags')).toBe('3 more tags today: 1 Standard pack')
    expect(ladderLine(ladder(2, 4), 'packs')).toBe('1 more pack today: 1 Standard pack')
    expect(ladderLine(ladder(2, 4), 'tags')).toBe('1 more tag today: 1 Standard pack')
    expect(ladderLine(ladder(12, 20), 'packs')).toBe('3 more packs today: 1 Deluxe pack')
    expect(ladderLine(ladder(15, 40), 'packs')).toBe('')
    expect(nextStep(ladder(7, 0), 'packs')?.id).toBe('packs-10')
  })
  it('a reached step comes first in the one line after a pack and after a batch', () => {
    expect(ladderHint(ladder(1, 0), 'packs')).toBe('2 more packs today: 1 Standard pack')
    expect(ladderHint(ladder(3, 0), 'packs')).toBe('A step is reached, claim 1 Standard pack · 3 more packs today: 1 Standard pack')
    expect(ladderHint(ladder(1, 2), 'tags')).toBe('3 more tags today: 1 Standard pack')
    // every step of the track played is reached: the other track is named
    expect(ladderHint(ladder(15, 2, ['packs-3', 'packs-6', 'packs-10', 'packs-15']), 'packs')).toBe('3 more tags today: 1 Standard pack')
    // ... unless its steps cannot move
    expect(ladderHint(ladder(15, 2, ['packs-3', 'packs-6', 'packs-10', 'packs-15'], false), 'packs')).toBe('')
    expect(ladderClaimLine(ladder(6, 0))).toBe('2 steps are reached, claim 2 Standard packs')
  })
  it('says why the tag steps stand still', () => {
    expect(tagsBlockedText(ladder(0, 0))).toBe('')
    expect(tagsBlockedText(ladder(0, 0, [], false))).toContain('none of your cards pays for another tag right now')
    expect(tagsBlockedText(ladder(0, 40, [], false))).toBe('') // every tag step is reached: nothing stands still
  })
  it('draws both tracks with the same parts: target, progress, reward, and Claim once reached', () => {
    const html = ladderHTML(ladder(3, 5, ['packs-3']), Date.parse('2026-11-25T20:00:00+00:00'))
    expect(html.match(/class="ladder-track /g)).toHaveLength(2)
    expect(html.match(/class="ladder-step /g)).toHaveLength(7)
    expect(html).toContain('Packs opened')
    expect(html).toContain('Tags added')
    expect(html).toContain('data-ladder="tags-5"') // reached, not claimed: a button
    expect(html).not.toContain('data-ladder="packs-3"') // claimed: no button
    expect(html).toContain('✓ Claimed')
    expect(html).toContain('3/6')
    expect(html).toContain('5/15')
    expect(html).toContain('starts again in <b data-countdown="2026-11-25T23:00:00+00:00">3 h 00 min</b>')
    expect(html).toContain('aria-label="Claim 1 Standard pack for 5 tags today"')
    expect(ladderHTML(ladder(0, 0, [], false))).toContain('ladder-blocked')
    expect(ladderHTML(ladder(0, 0))).not.toContain('ladder-blocked')
  })
  it('the words of a track and the state of a step', () => {
    expect(trackText('packs', 1)).toBe('1 pack opened today')
    expect(trackText('tags', 12)).toBe('12 paid tags added today')
    const [a, b, c] = ladder(3, 0, ['packs-3']).steps
    expect([stepState(a), stepState(b), stepState(c)]).toEqual(['claimed', 'open', 'open'])
    expect(stepState(ladder(6, 0, ['packs-3']).steps[1])).toBe('ready')
  })
})

// ---------------------------------------------------------------- S4: reaching the player

const ann = (id: string, at: string, notify = false, until: string | null = null): Announcement =>
  ({ id, kind: 'free_pack', title: id, text: '', at, until, href: '#/packs', notify })

describe('S4: announcements, the title and notifications', () => {
  const now = Date.parse('2026-11-25T14:00:00+00:00')
  const items = [
    ann('a', '2026-11-25T12:00:00+00:00', true),
    ann('b', '2026-11-25T13:00:00+00:00', false),
    ann('ahead', '2026-11-25T18:00:00+00:00', true),
    ann('over', '2026-11-25T10:00:00+00:00', true, '2026-11-25T13:30:00+00:00'),
  ]

  it('counts what is due: its moment has come and it has not ended', () => {
    expect(dueItems(items, now).map((a) => a.id)).toEqual(['a', 'b'])
    expect(dueItems(items, Date.parse('2026-11-25T18:00:01+00:00')).map((a) => a.id)).toEqual(['a', 'b', 'ahead'])
    expect(dueItems([ann('x', 'not a date')], now)).toEqual([])
  })
  it('the title carries the count in front', () => {
    expect(composeTitle(2, '', 'Home · Media Collection Organizer')).toBe('(2) Home · Media Collection Organizer')
    expect(composeTitle(0, '', 'Home · Media Collection Organizer')).toBe('Home · Media Collection Organizer')
    expect(composeTitle(3, '[test] ', 'Packs · Media Collection Organizer')).toBe('(3) [test] Packs · Media Collection Organizer')
    expect(composeTitle(120, '', 'Home')).toBe('(99+) Home')
  })
  it('notifies only switched-on kinds, once per id, and never while the page is in front', () => {
    const shown = new Set<string>()
    // not in front: the due item with `notify` is sent; the one without and the one ahead are not
    const first = pickNotifications(items, shown, now, false)
    expect(first.send.map((a) => a.id)).toEqual(['a'])
    expect(first.mark).toEqual(['a'])
    first.mark.forEach((id) => shown.add(id))
    // asked again: nothing is sent twice
    expect(pickNotifications(items, shown, now, false).send).toEqual([])
    // the next one becomes due while the page is in front: not sent, and remembered so it is not sent later either
    const later = Date.parse('2026-11-25T18:00:02+00:00')
    const front = pickNotifications(items, shown, later, true)
    expect(front.send).toEqual([])
    expect(front.mark.sort()).toEqual(['ahead', 'b'])
    front.mark.forEach((id) => shown.add(id))
    expect(pickNotifications(items, shown, later, false).send).toEqual([])
  })
  it('schedules the next look at the moment the next item becomes due, at the latest after a minute', () => {
    expect(nextDueIn(items, now)).toBe(4 * 3600_000)
    expect(nextDueIn([ann('a', '2026-11-25T12:00:00+00:00')], now)).toBeNull()
    expect(nextPollIn(items, now)).toBe(POLL_MS)
    expect(nextPollIn(items, Date.parse('2026-11-25T17:59:50+00:00'))).toBe(10_000 + DUE_GRACE_MS)
    expect(nextPollIn([], now)).toBe(POLL_MS)
  })
  it('remembers what was notified in the browser, and survives a browser without storage', () => {
    const mem = new Map<string, string>()
    const store = { getItem: (k: string) => mem.get(k) ?? null, setItem: (k: string, v: string) => void mem.set(k, v) }
    saveShown(new Set(['a', 'b']), store)
    expect([...loadShown(store)]).toEqual(['a', 'b'])
    expect(loadShown({ getItem: () => 'not json' }).size).toBe(0)
    expect(() => saveShown(new Set(['a']), { setItem: () => { throw new Error('full') } })).not.toThrow()
    expect(loadShown({ getItem: () => { throw new Error('blocked') } }).size).toBe(0)
  })
  it('in front means visible and focused', () => {
    expect(pageInFront({ visibilityState: 'visible', hasFocus: () => true })).toBe(true)
    expect(pageInFront({ visibilityState: 'visible', hasFocus: () => false })).toBe(false)
    expect(pageInFront({ visibilityState: 'hidden', hasFocus: () => true })).toBe(false)
  })
  it('the tab icon gets a dot', () => {
    const svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 46"><path d="M0 0"/></svg>'
    const out = dotIcon(svg)
    expect(out).toContain('<circle')
    expect(out.endsWith('</svg>')).toBe(true)
    expect(out.indexOf('<circle')).toBeGreaterThan(out.indexOf('<path'))
    expect(dotIcon('not an icon')).toBe('')
  })
  it('the switches: one per kind, a refused permission is said plainly and the switch stays off', () => {
    expect(Object.keys(NOTIFY_LABELS).sort()).toEqual(['deal', 'free_pack', 'offer', 'rush', 'streak'])
    expect(permissionVerdict('granted')).toEqual({ ok: true, text: '' })
    for (const p of ['denied', 'default', 'unsupported'] as const) {
      const v = permissionVerdict(p)
      expect(v.ok).toBe(false)
      expect(v.text).toContain('the switch stays off')
    }
    const off = { free_pack: false, offer: false, streak: false, deal: false, rush: false }
    expect(anyOn(off)).toBe(false)
    expect(notifyStatusText(off, 'default')).toMatch(/^All notifications are off/)
    expect(notifyStatusText({ ...off, streak: true }, 'granted')).toMatch(/^1 kind is switched on\. A notification comes only while the app is open and not in front/)
    expect(notifyStatusText({ ...off, streak: true, deal: true }, 'denied')).toContain('nothing is sent until you allow them')
  })
})

// ---------------------------------------------------------------- S1: the heartbeat and the play record

describe('S1: the play log', () => {
  it('the heartbeat follows the server, with a floor, and runs only while the server answers', () => {
    expect(heartbeatMs(30)).toBe(30_000)
    expect(heartbeatMs(1)).toBe(5_000)
    expect(heartbeatMs(undefined)).toBe(30_000)
    expect(heartbeatMs(Number.NaN)).toBe(30_000)
    expect(heartbeatRuns('online')).toBe(true)
    for (const s of ['connecting', 'offline', 'stopped'] as const) expect(heartbeatRuns(s)).toBe(false)
  })
  const sum = (days: number, packs: number, tags: number, minutes: number) =>
    ({ from: '2026-11-23', to: '2026-11-29', days_played: days, sessions: days, seconds: minutes * 60, minutes, packs: { bought: packs, free: 0, reward: 0, total: packs }, tags, checkins: days })
  const day = (d: string, o: Partial<PlayDay> = {}): PlayDay => ({
    day: d, played: false, sessions: 0, seconds: 0, minutes: 0, packs: { bought: 0, free: 0, reward: 0, total: 0 }, tags: 0, checked_in: false,
    first_action_at: null, last_action_at: null, ...o,
  })

  it('a week in the player own numbers, without a verdict', () => {
    expect(playSumText(sum(5, 41, 30, 52))).toBe('5 days · 41 packs · 30 tags · 52 minutes')
    expect(playSumText(sum(1, 1, 1, 1))).toBe('1 day · 1 pack · 1 tag · 1 minute')
    expect(playSumText(sum(3, 1200, 0, 0))).toBe(`3 days · ${(1200).toLocaleString()} packs · 0 tags · 0 minutes`)
  })
  it('a day is darker with more play', () => {
    const p = (total: number) => ({ bought: total, free: 0, reward: 0, total })
    expect(dayShade(day('2026-11-01'))).toBe(0)
    expect(dayShade(day('2026-11-01', { played: true, minutes: 1 }))).toBe(1)
    expect(dayShade(day('2026-11-01', { played: true, packs: p(3) }))).toBe(2)
    expect(dayShade(day('2026-11-01', { played: true, packs: p(4), tags: 10 }))).toBe(3)
    expect(dayShade(day('2026-11-01', { played: true, packs: p(10), tags: 15 }))).toBe(4)
  })
  it('a day in words', () => {
    const f = (iso: string) => iso
    expect(dayText(day('2026-11-23'), f)).toBe('2026-11-23: not played')
    expect(dayText(day('2026-11-24', { played: true, packs: { bought: 3, free: 1, reward: 0, total: 4 }, tags: 12, minutes: 18, checked_in: true }), f))
      .toBe('2026-11-24: 4 packs, 12 tags, 18 minutes, checked in')
  })
  it('draws both weeks and one cell a day, with the check-in and today marked', () => {
    const log: PlayLog = {
      today: '2026-11-25',
      days: [day('2026-11-23'), day('2026-11-24', { played: true, packs: { bought: 2, free: 0, reward: 0, total: 2 }, checked_in: true }), day('2026-11-25', { played: true, minutes: 3 })],
      this_week: sum(2, 2, 0, 3), last_week: sum(0, 0, 0, 0),
    }
    const html = playHTML(log)
    expect(html.match(/class="play-day /g)).toHaveLength(3)
    expect(html.match(/is-checkin/g)).toHaveLength(1)
    expect(html.match(/is-today/g)).toHaveLength(1)
    expect(html).toContain('This week')
    expect(html).toContain('Last week')
    expect(html).toContain('2 days played')
    expect(html).toContain('0 days played')
    expect(html).toContain('2 packs · 0 tags · 3 minutes')
    // a record, not a score
    expect(html).not.toMatch(/goal|target|score|best|only \d|should|keep it up/i)
  })
})

// ---------------------------------------------------------------- S6: welcome back

describe('S6: welcome back', () => {
  const base: WelcomeBack = {
    show: true, since: '2026-11-21T10:00:00+00:00', away_days: 4, value_then: 1200, value_now: 1320, value_change: 0.1, value_coins: 120,
    top_cards: [
      { media_id: 7, treatment: 'holo', treatment_name: 'Holo', title: 'Beach', code: '#007', thumb_url: '/api/media/7/thumb', then: 200, now: 260, change: 0.3 },
      { media_id: 9, treatment: 'foil', treatment_name: 'Foil', title: 'Clip', code: '#009', thumb_url: null, then: 80, now: 80, change: 0 },
    ],
    sealed_packs: { standard: 1, deluxe: 2 }, sealed_total: 3, free_packs: 2, offer: null,
    claimable: { milestones: 1, goals: 2, mastery_levels: 0, sets: 0, ladder: 0, total: 3 },
    streak: { streak_days: 11, checked_in_today: false, freezes: 0, streak_pending: { streak_days: 6, freeze_used: 0, streak_broken_from: 11, freeze_earned: false, reward: [] } },
  }
  const checked = { ...base.streak, checked_in_today: true, streak_pending: null }
  const none = { milestones: 0, goals: 0, mastery_levels: 0, sets: 0, ladder: 0, total: 0 }

  it('the one main button: the check-in, then a sealed pack, a free pack, a claim, an offer, the shop', () => {
    expect(welcomeAction(base)).toEqual({ kind: 'checkin', label: "Do today's check-in" })
    expect(welcomeAction({ ...base, streak: checked })).toEqual({ kind: 'open', label: 'Open a pack · 3 sealed', packId: 'deluxe' })
    expect(welcomeAction({ ...base, streak: checked, sealed_total: 0, sealed_packs: {} })).toEqual({ kind: 'free', label: 'Claim your 2 free packs' })
    expect(welcomeAction({ ...base, streak: checked, sealed_total: 0, sealed_packs: {}, free_packs: 1 }).label).toBe('Claim your free pack')
    expect(welcomeAction({ ...base, streak: checked, sealed_total: 0, sealed_packs: {}, free_packs: 0 })).toEqual({ kind: 'claim', label: 'Claim 3 rewards' })
    const offer = { media_id: 7, treatment: 'holo', price: 300, expires_at: NEXT }
    expect(welcomeAction({ ...base, streak: checked, sealed_total: 0, sealed_packs: {}, free_packs: 0, claimable: none, offer }).kind).toBe('offer')
    expect(welcomeAction({ ...base, streak: checked, sealed_total: 0, sealed_packs: {}, free_packs: 0, claimable: none })).toEqual({ kind: 'shop', label: 'To the pack shop' })
  })
  it('says what changed: the value then and now', () => {
    expect(valueLine(base)).toBe(`Your collection was worth 🪙 ${(1200).toLocaleString()} when you left and is worth 🪙 ${(1320).toLocaleString()} now. ▲ 10% (+120 coins).`)
    expect(valueLine({ value_then: 500, value_now: 450, value_change: -0.1, value_coins: -50 })).toContain('▼ 10% (−50 coins).')
    expect(valueLine({ value_then: 500, value_now: 500, value_change: 0, value_coins: 0 })).toContain('It did not move.')
    expect(valueLine({ value_then: 0, value_now: 0, value_change: 0, value_coins: 0 })).toBe('You hold no cards yet: every card comes out of a pack.')
  })
  it("lists what waits, the streak's state first", () => {
    const lines = waitingLines(base)
    expect(lines[0]).toBe('🔥 Check-in: Your streak dropped from 11 to 6: a missed day without a freeze halves it')
    expect(lines).toContain('✦ 3 sealed packs to open')
    expect(lines).toContain('🎁 2 free packs to claim')
    expect(lines).toContain('★ To claim: 2 goals, 1 milestone')
    expect(waitingLines({ ...base, streak: checked, sealed_total: 0, free_packs: 0, claimable: none })).toEqual(['🔥 Day 11 of your streak, checked in today'])
    expect(waitingLines({ ...base, free_packs: 0 })).toContain("🎁 Today's free pack, after the check-in")
  })
  it('the panel: each moved card opens its card panel, one main button, and a way to close it', () => {
    const html = welcomeHTML(base)
    expect(html).toContain('You were away for 4 days.')
    expect(html).toContain('data-welcome-card="7"')
    expect(html).toContain('data-welcome-card="9"')
    expect(html.match(/btn-main/g)).toHaveLength(1)
    expect(html).toContain('data-welcome="act" data-kind="checkin"')
    expect(html.match(/data-welcome="dismiss"/g)).toHaveLength(2)
    expect(html).not.toContain('<dialog')
    expect(awayText(3)).toBe('3 days')
    expect(awayText(1)).toBe('1 day')
    expect(awayText(21)).toBe('3 weeks')
  })
})

// ---------------------------------------------------------------- S7, S8

describe('S7 and S8: versions per pack, and the exact distance', () => {
  it('says what a pack does for versions, as an average', () => {
    expect(packVersionsText(2.43)).toBe(`On average one pack fills about ${(2.4).toLocaleString(undefined, { maximumFractionDigits: 1 })} of your open version slots.`)
    expect(packVersionsText(1)).toBe('On average one pack fills about 1 of your open version slots.')
    expect(packVersionsText(0.48)).toBe('On average about 1 in 2 packs fills one of your open version slots.')
    expect(packVersionsText(0.3)).toBe('On average about 1 in 3 packs fills one of your open version slots.')
    expect(packVersionsText(0.0004)).toBe(`On average about 1 in ${(2500).toLocaleString()} packs fills one of your open version slots.`)
    expect(packVersionsText(0)).toBe('None of your version slots is open for this pack right now.')
    expect(packVersionsText(undefined)).toBe('')
    for (const v of [2.43, 0.48, 0.0004]) expect(packVersionsText(v)).toMatch(/^On average/)
  })
  it('names the distance to a milestone in versions', () => {
    expect(versionsToText(14, 0.12)).toBe('14 versions to 12%')
    expect(versionsToText(1, 0.125)).toBe('1 version to 12.5%')
    expect(versionsToText(1500, 0.5)).toBe(`${(1500).toLocaleString()} versions to 50%`)
    expect(nextGoalText({ kind: 'milestone', title: 'Reach 12% of all versions', progress: 10, target: 12, reward: STD, versions_needed: 14, at: 0.12 })?.small)
      .toBe('14 versions to 12% · 1 Standard pack')
    // reached: only the claim is left, so the title stays
    expect(nextGoalText({ kind: 'milestone', title: 'Reach 12%', progress: 12, target: 12, reward: STD, claimable: true, versions_needed: 0, at: 0.12 })?.small).toBe('Reach 12% · 1 Standard pack')
    expect(nextGoalText({ kind: 'mastery', title: 'Reach collector level 1', progress: 0, target: 10, reward: STD })?.small).toBe('Reach collector level 1 · 1 Standard pack')
    expect(milestonesHTML({ claimable: [], claimable_packs: [], next: { at: 0.12, reward: STD, versions_needed: 14 } })).toContain('14 versions to 12%')
    expect(milestonesHTML({ claimable: [], claimable_packs: [], next: { at: 0.12, reward: STD } })).toContain('<b>12%</b>')
  })
})

// ---------------------------------------------------------------- F2, F3, F4 and the leftovers

describe('F2: one price in the card panel', () => {
  // The history has the Normal price as a whole number and the factor rounded to four places.
  // Exact: 20.4 × 2.4749 = 50.49 -> 50. From the history: 20 × 2.4749 = 49.5 -> 50 or 49: a coin off.
  const history = {
    media_id: 1, tick_hours: 6, value: 21, treatment_value: { normal: 1, foil: 2.4049 }, next_tick_at: NEXT,
    points: [{ at: '2026-11-24T12:00:00+00:00', price: 20 }, { at: '2026-11-25T12:00:00+00:00', price: 21 }],
    days: [{ date: '2026-11-24', price: 20, change: null, change_coins: null }, { date: '2026-11-25', price: 21, change: 0.05, change_coins: 1 }],
  }
  it('the server price of the version wins; the history is only the fallback', () => {
    expect(Math.round(21 * 2.4049)).toBe(51) // what the table and the chart made of it
    expect(priceToday({ normal: 21, foil: 50 }, 'foil', history)).toBe(50) // what the server says
    expect(priceToday({}, 'foil', history)).toBe(51)
    expect(priceToday({}, 'normal', null, 21)).toBe(21)
  })
  it('the table row for today and the chart header take that same number', () => {
    const today = priceToday({ normal: 21, foil: 50 }, 'foil', history)
    const rows = dayRows(history.days, 2.4049, today)
    expect(rows[0].price).toBe(50) // newest first: today
    expect(rows[1].price).toBe(Math.round(20 * 2.4049)) // older days keep the history
    expect(dayRows(history.days, 2.4049)[0].price).toBe(51) // without it: the old behaviour
    const html = priceChartPanelHTML(history as never, 'week', 'foil', { now: today })
    expect(html).toContain('<b>50</b>')
    expect(priceChartPanelHTML(history as never, 'week', 'foil')).toContain('<b>51</b>')
  })
})

describe('F2: the whole price column follows the one price', () => {
  // Seen in the test profile: a card worth 5.49 as Normal (shown as 5) with a Foil factor of 3.4618.
  // The server says a Foil is worth 19; the history made 5 x 3.4618 = 17 of it, in the chart and in every table row.
  const history = {
    media_id: 1, tick_hours: 6, value: 5, treatment_value: { normal: 1, foil: 3.4618 }, next_tick_at: NEXT,
    points: [{ at: '2026-11-24T12:00:00+00:00', price: 5 }, { at: '2026-11-25T12:00:00+00:00', price: 5 }],
    days: [{ date: '2026-11-23', price: 6, change: null, change_coins: null }, { date: '2026-11-24', price: 5, change: -0.1667, change_coins: -1 }, { date: '2026-11-25', price: 5, change: 0, change_coins: 0 }],
  }
  it('scales the history so that today is the server price', () => {
    const today = priceToday({ normal: 5, foil: 19 }, 'foil', history)
    const k = priceFactor(today, 'foil', history)
    expect(today).toBe(19)
    expect(k).toBeCloseTo(3.8, 5)
    const rows = dayRows(history.days, k, today)
    // today and yesterday had the same Normal price and "no change": they show the same Foil price
    expect(rows.map((r) => r.price)).toEqual([19, 19, 23])
    expect(rows[0].dir).toBe('flat')
    // before: 17 in both rows, 19 in the sentence
    expect(dayRows(history.days, 3.4618).map((r) => r.price)).toEqual([17, 17, 21])
  })
  it('Normal is never scaled, and a card without a history price keeps the treatment factor', () => {
    expect(priceFactor(5, 'normal', history)).toBe(1)
    expect(priceFactor(19, 'foil', { value: 0, treatment_value: { foil: 3.4618 } })).toBe(3.4618)
    expect(priceFactor(19, 'foil', null)).toBe(1)
  })
  it('the chart draws its line with the same factor', () => {
    const html = priceChartPanelHTML(history as never, 'week', 'foil', { now: 19, factor: 3.8 })
    expect(html).toContain('<b>19</b>')
    expect(html).not.toContain('>17<')
  })
})

describe('F3, F4 and the leftovers', () => {
  it('the Stats percentage keeps one decimal while it counts', () => {
    expect(statsPctText(0)).toBe('0.0%')
    expect(statsPctText(12)).toBe('12.0%')
    expect(statsPctText(3.456)).toBe('3.5%')
  })
  it("the coin history uses the server's name for a reason", () => {
    expect(reasonLabel('ladder', 'Ladder step')).toBe('Ladder step')
    expect(reasonLabel('dev_test', 'Test coins')).toBe('Test coins')
  })
  it('the config warning is shown once per message', () => {
    const msg = 'Your own economy.toml could not be read: selling: Extra inputs are not permitted. The built-in numbers are used.'
    expect(warningIsNew(msg, null)).toBe(true)
    expect(warningIsNew(msg, msg)).toBe(false)
    expect(warningIsNew(`${msg} x`, msg)).toBe(true)
    expect(warningIsNew(null, msg)).toBe(false)
    expect(warningIsNew('', null)).toBe(false)
  })
  it('the welcome tour ends with the Stop button in a tab and with closing the window in the app window', () => {
    const steps = TOURS.find((t) => t.id === 'welcome')!.steps
    const stop = steps.find((s) => s.target?.includes('[data-tour="stop"]'))!
    const win = steps.find((s) => s.target?.startsWith('#app.in-window'))!
    expect(stop.target).toContain(':not(.in-window)')
    expect(stop.body).not.toMatch(/Click here to shut everything down/)
    expect(win.title).toBe('Closing the app')
    expect(win.body).toContain('Close this window')
    expect(steps.indexOf(win)).toBe(steps.length - 1)
  })
  it('no tour and no review button says a review pays coins (D2)', () => {
    const review = TOURS.flatMap((t) => t.steps).find((s) => s.title === 'Review')!
    expect(review.body).toContain('pays no coins')
    expect(review.body).not.toMatch(/bonus it pays/)
  })
})
