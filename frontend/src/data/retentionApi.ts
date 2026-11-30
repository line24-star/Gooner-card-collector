/**
 * Client for what v0.10.0 added to bring the player back: the day's ladder, the play log, the
 * welcome back, the announcements and the notification switches.
 */

import { ApiError, withClient, type ApiFreePack, type ApiStreak } from './api.ts'
import type { ClaimResult, PackCount } from './economyApi.ts'

async function call<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, withClient(init))
  if (!r.ok) {
    let detail: unknown = r.statusText
    try { detail = ((await r.json()) as { detail?: unknown }).detail ?? detail } catch { /* not JSON */ }
    throw new ApiError(r.status, detail)
  }
  return (await r.json()) as T
}

const send = <T>(method: 'POST' | 'PUT', url: string, body?: unknown) =>
  call<T>(url, {
    method,
    headers: body !== undefined ? { 'Content-Type': 'application/json' } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })

// ---- the ladder of the day ----

export interface LadderStep {
  id: string
  kind: 'packs' | 'tags'
  target: number
  progress: number
  reward: PackCount[]
  reached: boolean
  claimed: boolean
}

export interface Ladder {
  day: string
  /** When the day ends and the ladder starts again (ISO). */
  ends_at: string
  packs_today: number
  tags_today: number
  steps: LadderStep[]
  claimable: number
  claimable_packs: PackCount[]
  /** False when no card of the player pays for another tag: the tag steps cannot move. Missing in a claim's answer. */
  tags_possible?: boolean
}

export const fetchLadder = () => call<Ladder>('/api/economy/ladder')
export const claimLadderStep = (step: string) =>
  send<ClaimResult & { ladder: Ladder }>('POST', `/api/economy/ladder/${encodeURIComponent(step)}/claim`)

// ---- the play log ----

export interface PackSplit { bought: number; free: number; reward: number; total: number }
export interface PlayDay {
  day: string
  played: boolean
  sessions: number
  seconds: number
  minutes: number
  packs: PackSplit
  tags: number
  checked_in: boolean
  first_action_at: string | null
  last_action_at: string | null
}
export interface PlaySum {
  from: string
  to: string
  days_played: number
  sessions: number
  seconds: number
  minutes: number
  packs: PackSplit
  tags: number
  checkins: number
}
export interface PlayLog { today: string; days: PlayDay[]; this_week: PlaySum; last_week: PlaySum }

export const fetchPlayLog = (days = 30) => call<PlayLog>(`/api/play/log?days=${days}`)

export interface HeartbeatResult { day: string; sessions: number; seconds: number; heartbeat_seconds: number; welcome_back: boolean }
export const sendHeartbeat = (visible: boolean) => send<HeartbeatResult>('POST', '/api/play/heartbeat', { visible })

// ---- welcome back ----

export interface WelcomeCard {
  media_id: number
  treatment: string
  treatment_name: string
  title: string
  code: string
  thumb_url: string | null
  then: number
  now: number
  /** A fraction: 0.12 = up 12%. */
  change: number
}

export interface WelcomeBack {
  show: true
  since: string
  away_days: number
  value_then: number
  value_now: number
  value_change: number
  value_coins: number
  top_cards: WelcomeCard[]
  sealed_packs: Record<string, number>
  sealed_total: number
  free_packs: number
  free_pack?: ApiFreePack
  offer: { media_id: number; treatment: string; price: number; expires_at: string } | null
  claimable: { milestones: number; goals: number; mastery_levels: number; sets: number; ladder: number; total: number }
  streak: ApiStreak
}

export const fetchWelcomeBack = () => call<WelcomeBack | { show: false; away_days_needed?: number }>('/api/play/welcome-back')
export const ackWelcomeBack = () => send<{ acknowledged: boolean }>('POST', '/api/play/welcome-back/ack')

// ---- announcements and the notification switches ----

export type NotifyKind = 'free_pack' | 'offer' | 'streak' | 'deal' | 'rush'
export const NOTIFY_KINDS: NotifyKind[] = ['free_pack', 'offer', 'streak', 'deal', 'rush']
export type NotifySettings = Record<NotifyKind, boolean>

export interface Announcement {
  id: string
  kind: NotifyKind
  title: string
  text: string
  /** When it starts to count (ISO). It can lie ahead: the next timed pack, the evening's streak warning. */
  at: string
  until: string | null
  href: string
  /** The player switched system notifications on for this kind. */
  notify: boolean
}

export interface Announcements { now: string; items: Announcement[]; settings: NotifySettings }

export const fetchAnnouncements = () => call<Announcements>('/api/play/announcements')
export const fetchNotifySettings = () => call<NotifySettings>('/api/settings/notifications')
export const putNotifySettings = (change: Partial<NotifySettings>) => send<NotifySettings>('PUT', '/api/settings/notifications', change)
