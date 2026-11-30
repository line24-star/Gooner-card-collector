/** Client for /api/account (the Player page) and the coin history. */

import { ApiError, withClient } from './api.ts'

export interface Account {
  name: string
  since: string | null
  coins: number
  packs_opened: number
  streak_days: number
  earned: number
  spent: number
  by_reason: { reason: string; total: number; count: number; label?: string }[]
  cards_total: number
  cards_owned: number
  media_folder: string
  log_folder: string
}

export interface Tx {
  id: number
  amount: number
  reason: string
  /** The server's plain-language name for the reason (v0.10.0). */
  label?: string
  ref: string
  balance_after: number
  created_at: string
}

async function call<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, withClient(init))
  if (!r.ok) {
    let detail: unknown = r.statusText
    try { detail = ((await r.json()) as { detail?: unknown }).detail ?? detail } catch { /* not JSON */ }
    throw new ApiError(r.status, detail)
  }
  if (r.status === 204) return undefined as T
  return (await r.json()) as T
}

export const fetchAccount = () => call<Account>('/api/account')

export const renameAccount = (name: string) =>
  call<Account>('/api/account', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name }) })

export const openLogFolder = () => call<void>('/api/account/logs/open', { method: 'POST' })

/** Wipe the player's progress (coins, packs, cards, tags, streak, checklist, tours). The library stays. */
export const resetAccount = () =>
  call<Account>('/api/account/reset', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ confirm: 'RESET' }) })

export const fetchTransactions = (limit = 30, reason = '') =>
  call<Tx[]>(`/api/economy/transactions?limit=${limit}${reason ? `&reason=${encodeURIComponent(reason)}` : ''}`)

/** One reason of the coin history with the server's own name for it, how often it occurs and its sum. */
export interface ReasonRow { reason: string; label: string; count: number; total: number; active: boolean }
/** `filters`: the reasons to offer as a filter; `old`: reasons that can no longer appear. */
export const fetchReasons = () => call<{ filters: ReasonRow[]; old: ReasonRow[] }>('/api/economy/transactions/reasons')

/**
 * The name of a ledger reason. The server sends it (`label`, v0.10.0) and it is used as it is;
 * only a row without one (an older server) is shown as written, spaced.
 */
export function reasonLabel(reason: string, label?: string | null): string {
  return label || reason.replace(/[_-]+/g, ' ').replace(/^./, (c) => c.toUpperCase())
}
