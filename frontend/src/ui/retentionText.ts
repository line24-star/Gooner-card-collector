/**
 * The words of v0.10.0's reasons to come back: the timed free pack, the streak, the day's ladder,
 * the play record and the distance to a milestone. Pure functions: every sentence is tested.
 *
 * Language rule (collection-visibility spec, section 9): nothing here says "complete", "finished",
 * "all caught up" or "nothing to do". A state without an action names what comes next and when.
 */

import { rewardText, type PackCount } from '../data/economyApi.ts'
import type { Ladder, LadderStep, PlayDay, PlaySum } from '../data/retentionApi.ts'
import type { CheckinOutcome, FreePack, Streak } from '../data/types.ts'

const PACK_NAMES: Record<string, string> = { standard: 'Standard', deluxe: 'Deluxe', premium: 'Premium' }
const packName = (id: string | null | undefined): string => (id ? PACK_NAMES[id] ?? id : 'free')
const plural = (n: number, one: string, many = `${one}s`): string => (n === 1 ? one : many)

/** "6 hours", "90 minutes": the time between two timed packs. */
export function everyText(hours: number): string {
  if (hours >= 1 && Number.isInteger(hours)) return `${hours} ${plural(hours, 'hour')}`
  const min = Math.round(hours * 60)
  return `${min} ${plural(min, 'minute')}`
}

// ---------------------------------------------------------------- S2: the free packs

export interface FreePackLine {
  title: string
  note: string
  /** The third line: its words, and the moment (ISO) its clock counts down to. `at` null: no clock (the timer stands still). */
  clock: { before: string; at: string | null }
}

/**
 * What the free-pack tile says: how many wait, what the next claim gives, and when the next one
 * arrives. null when the game has no free pack. The tile always has its three lines, so claiming
 * does not change its height.
 */
export function freePackLine(f: FreePack): FreePackLine | null {
  if (!f.pack && !f.timed.pack) return null
  const t = f.timed
  const running = t.waiting < t.cap && t.nextAt ? t.nextAt : null
  const still = `No more arrive while ${t.cap} wait`
  if (f.count > 0) {
    return {
      title: f.count === 1 ? 'A free pack is ready' : `${f.count} free packs are ready`,
      note: `Next claim: 1 ${packName(f.pack)} pack.`,
      clock: running ? { before: 'Another arrives in', at: running } : { before: still, at: null },
    }
  }
  const clock = running ? { before: 'One arrives in', at: running } : { before: still, at: null }
  if (f.needsCheckin) return { title: 'Free pack: check in first', note: `Then claim today's ${packName(f.pack)} pack.`, clock }
  return { title: 'The next free pack', note: `One with every price update (${everyText(t.everyHours)}), at most ${t.cap} wait.`, clock }
}

/** The short form for the Packs button's tooltip and the pack overlay: "2 free packs ready" or "". */
export function freeReadyText(count: number): string {
  return count > 0 ? `${count} free ${plural(count, 'pack')} ready` : ''
}

/** The toast after a claim: what landed, and what is left. */
export function freeClaimedText(packId: string, left: number): string {
  return `1 ${packName(packId)} pack is in your packs, sealed${left > 0 ? ` · ${left} more free ${plural(left, 'pack')} to claim` : ''}`
}

// ---------------------------------------------------------------- S3: the streak

/** "in 3 days", "tomorrow", "today": until a streak reward, counted in check-ins still to do. */
export function inDaysText(days: number, checkedInToday: boolean): string {
  // `days` counts today's check-in while it is missing: 1 = the next check-in pays.
  if (days <= 0) return 'today'
  if (!checkedInToday) return days === 1 ? "with today's check-in" : `in ${days} check-ins, today's included`
  return days === 1 ? 'tomorrow' : `in ${days} days`
}

/** What a missed day costs: said the same way everywhere. */
export const MISSED_DAY_RULE = 'A freeze covers one missed day; without one the streak is halved.'

/** The flame's label in the top bar: the number, and words only at risk. */
export function flameLabel(days: number, s: Pick<Streak, 'atRisk' | 'checkedInToday'>): string {
  if (s.atRisk) return `Day ${days} of your streak is at risk: today's check-in is missing. ${MISSED_DAY_RULE}`
  if (days <= 0) return 'No streak yet: check in today to start one'
  return `Day ${days} of your streak${s.checkedInToday ? '' : " · today's check-in is still open"}`
}

/** The lines of the streak popover, in order. */
export function streakLines(days: number, s: Streak): string[] {
  const out: string[] = []
  if (s.atRisk) out.push(`Today's check-in is missing. Check in before midnight to keep day ${days}.`)
  else if (!s.checkedInToday) out.push(days > 0 ? "Today's check-in is still open." : 'Check in today to start your streak.')
  else out.push('Checked in today.')
  if (s.nextReward) {
    const packs = rewardText(s.nextReward.reward)
    out.push(`Next streak reward: ${packs || 'a pack'} on day ${s.nextReward.atDay}, ${inDaysText(s.nextReward.inDays, s.checkedInToday)}.`)
  }
  // `dailyPack` here: the pack a long streak turns the day's free pack into (from the rules).
  if (s.dailyPack && s.dailyPackFrom > 0) {
    out.push(days >= s.dailyPackFrom
      ? `From day ${s.dailyPackFrom} on, the day's free pack is a ${packName(s.dailyPack)} pack: yours is.`
      : `From day ${s.dailyPackFrom} on, the day's free pack is a ${packName(s.dailyPack)} pack.`)
  }
  out.push(`${MISSED_DAY_RULE} You earn a freeze every ${s.freezeEvery} days and hold at most ${s.maxFreezes}.`)
  return out
}

/** "2 of 2 freezes held". */
export function freezesText(s: Pick<Streak, 'freezes' | 'maxFreezes'>): string {
  return `${s.freezes} of ${s.maxFreezes} ${plural(s.maxFreezes, 'freeze')} held`
}

/**
 * What today's check-in will do (the tile, before the click), from `streak_pending`:
 * a streak that dropped, a freeze that is used, the reward and the freeze it earns.
 */
export function pendingText(p: CheckinOutcome | null, days: number): string {
  if (!p) return days > 0 ? `Keeps your ${days}-day streak going` : 'Starts your streak'
  const parts: string[] = []
  if (p.brokenFrom != null) parts.push(`Your streak dropped from ${p.brokenFrom} to ${p.streakDays}: a missed day without a freeze halves it`)
  else if (p.freezeUsed > 0) parts.push(`${p.freezeUsed === 1 ? 'A freeze covers' : `${p.freezeUsed} freezes cover`} the ${plural(p.freezeUsed, 'day')} you missed: day ${p.streakDays} of your streak`)
  else parts.push(p.streakDays <= 1 ? 'Starts your streak' : `Day ${p.streakDays} of your streak`)
  const packs = rewardText(p.reward)
  if (packs) parts.push(`pays ${packs}`)
  if (p.freezeEarned) parts.push('earns a freeze')
  return parts.join(' · ')
}

/** What the check-in did (the toast after the click). */
export function checkedInText(r: { streakDays: number; freezeUsed: number; brokenFrom: number | null; freezeEarned: boolean; reward: PackCount[] }): string {
  const parts: string[] = []
  if (r.brokenFrom != null) parts.push(`Your streak dropped from ${r.brokenFrom} to ${r.streakDays}: a day was missed and no freeze was left`)
  else if (r.freezeUsed > 0) parts.push(`${r.freezeUsed === 1 ? 'A freeze' : `${r.freezeUsed} freezes`} covered the ${plural(r.freezeUsed, 'day')} you missed: day ${r.streakDays} of your streak`)
  else parts.push(`Day ${r.streakDays} of your streak`)
  const packs = rewardText(r.reward)
  if (packs) parts.push(`streak reward: +${packs}, in your packs`)
  if (r.freezeEarned) parts.push('you earned a freeze')
  parts.push('your free pack is ready')
  return parts.join(' · ')
}

// ---------------------------------------------------------------- S5: the ladder of the day

const UNIT: Record<LadderStep['kind'], [string, string]> = { packs: ['pack', 'packs'], tags: ['tag', 'tags'] }

/** The first step of a track that is not reached yet, or null when every step of it is. */
export function nextStep(l: Pick<Ladder, 'steps'>, kind: LadderStep['kind']): LadderStep | null {
  return l.steps.filter((s) => s.kind === kind && !s.reached).sort((a, b) => a.target - b.target)[0] ?? null
}

/** "2 more packs today: 1 Standard pack", or '' when every step of the track is reached. */
export function ladderLine(l: Pick<Ladder, 'steps'>, kind: LadderStep['kind']): string {
  const step = nextStep(l, kind)
  if (!step) return ''
  const left = Math.max(1, step.target - step.progress)
  return `${left.toLocaleString()} more ${plural(left, ...UNIT[kind])} today: ${rewardText(step.reward)}`
}

/** A step that is reached and not claimed says so first: "A step is reached, claim 1 Standard pack". */
export function ladderClaimLine(l: Pick<Ladder, 'claimable' | 'claimable_packs'>): string {
  if (!l.claimable) return ''
  return `${l.claimable === 1 ? 'A step is reached' : `${l.claimable} steps are reached`}, claim ${rewardText(l.claimable_packs)}`
}

/** Why the tag steps stand still, or '' when a tag can still pay. */
export function tagsBlockedText(l: Pick<Ladder, 'tags_possible' | 'steps'>): string {
  if (l.tags_possible !== false || !nextStep(l, 'tags')) return ''
  return 'The tag steps count tags that pay coins, and none of your cards pays for another tag right now. Pull new cards from packs: every new card can be tagged.'
}

/** The state of one step, for its label and for screen readers. */
export function stepState(s: LadderStep): 'claimed' | 'ready' | 'open' {
  return s.claimed ? 'claimed' : s.reached ? 'ready' : 'open'
}

/** "3 of 6 packs opened today", "0 of 5 paid tags added today". */
export function trackText(kind: LadderStep['kind'], done: number): string {
  return kind === 'packs'
    ? `${done.toLocaleString()} ${plural(done, 'pack')} opened today`
    : `${done.toLocaleString()} paid ${plural(done, 'tag')} added today`
}

// ---------------------------------------------------------------- S7: what a pack does for versions

/**
 * "On average one pack fills about 2.4 of your open version slots." from 1 up, "On average about
 * 1 in 3 packs fills one of your open version slots." below it. An average, and it says so: a
 * single pack can fill more, or none.
 */
export function packVersionsText(v: number | undefined): string {
  if (v === undefined || !Number.isFinite(v)) return ''
  if (v <= 0) return 'None of your version slots is open for this pack right now.'
  if (v >= 0.95) return `On average one pack fills about ${Number(v.toFixed(1)).toLocaleString(undefined, { maximumFractionDigits: 1 })} of your open version slots.`
  return `On average about 1 in ${Math.max(2, Math.round(1 / v)).toLocaleString()} packs fills one of your open version slots.`
}

// ---------------------------------------------------------------- S8: the exact distance

/** "14 versions to 12%". The share is shown with one decimal only when it has one. */
export function versionsToText(versions: number, at: number): string {
  const pct = (at * 100).toLocaleString('en-US', { maximumFractionDigits: 1 })
  return `${versions.toLocaleString()} ${plural(versions, 'version')} to ${pct}%`
}

// ---------------------------------------------------------------- S1: your play

/** "3 days · 12 packs · 40 tags · 52 minutes": a record, in the player's own numbers, without a verdict. */
export function playSumText(s: Pick<PlaySum, 'days_played' | 'packs' | 'tags' | 'minutes'>): string {
  return [
    `${s.days_played.toLocaleString()} ${plural(s.days_played, 'day')}`,
    `${s.packs.total.toLocaleString()} ${plural(s.packs.total, 'pack')}`,
    `${s.tags.toLocaleString()} ${plural(s.tags, 'tag')}`,
    `${s.minutes.toLocaleString()} ${plural(s.minutes, 'minute')}`,
  ].join(' · ')
}

/** How dark a day's cell is, 0 (not played) to 4, from what was done that day. */
export function dayShade(d: Pick<PlayDay, 'played' | 'packs' | 'tags' | 'minutes'>): 0 | 1 | 2 | 3 | 4 {
  if (!d.played) return 0
  const amount = d.packs.total + d.tags / 5 + d.minutes / 10
  return amount >= 12 ? 4 : amount >= 6 ? 3 : amount >= 2 ? 2 : 1
}

/** A day's cell as words: "Mon 23 Nov: 4 packs, 12 tags, 18 minutes, checked in". */
export function dayText(d: PlayDay, format: (iso: string) => string = dayName): string {
  if (!d.played) return `${format(d.day)}: not played`
  const parts = [
    `${d.packs.total.toLocaleString()} ${plural(d.packs.total, 'pack')}`,
    `${d.tags.toLocaleString()} ${plural(d.tags, 'tag')}`,
    `${d.minutes.toLocaleString()} ${plural(d.minutes, 'minute')}`,
  ]
  if (d.checked_in) parts.push('checked in')
  return `${format(d.day)}: ${parts.join(', ')}`
}

function dayName(iso: string): string {
  const d = new Date(`${iso}T12:00:00`)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' })
}
