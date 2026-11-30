/**
 * The one-file app found the player's own economy.toml but could not read it (v0.10.0): the
 * built-in numbers are used. The page says so once per message in this browser (a toast that
 * stays a while); the Player page keeps showing the line while the file stays as it is.
 */

import { toast } from './toast.ts'

const KEY = 'mco.configWarning.shown'

/** Was this exact message shown before in this browser? A new error (the file changed) is shown again. */
export function warningIsNew(message: string | null | undefined, lastShown: string | null): boolean {
  return Boolean(message) && message !== lastShown
}

export function showConfigWarning(message: string | null | undefined): void {
  let last: string | null = null
  try { last = localStorage.getItem(KEY) } catch { /* private mode: it is shown again after a reload */ }
  if (!message) {
    // The file was repaired or removed: a later error is new again, even with the same words.
    try { localStorage.removeItem(KEY) } catch { /* nothing to forget */ }
    return
  }
  if (!warningIsNew(message, last)) return
  toast(message, { kind: 'warn', ms: 15000, action: { label: 'Player page', href: '#/account' } })
  try { localStorage.setItem(KEY, message) } catch { /* see above */ }
}
