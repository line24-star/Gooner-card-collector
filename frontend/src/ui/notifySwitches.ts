/**
 * The notification switches of the Player page (v0.10.0): one per kind, all off at first.
 * Switching one on needs the browser's permission; a refused permission is said plainly and the
 * switch stays off. The rules are pure functions; the page only draws them.
 */

import type { NotifyKind, NotifySettings } from '../data/retentionApi.ts'

export const NOTIFY_LABELS: Record<NotifyKind, { title: string; note: string }> = {
  free_pack: { title: 'Free pack', note: 'A free pack has arrived, or today\'s is waiting.' },
  offer: { title: "Collector's offer", note: 'A collector makes an offer for one of your cards.' },
  streak: { title: 'Streak warning', note: 'In the evening, when today\'s check-in is still missing.' },
  deal: { title: 'Shop deal', note: 'A pack is cheaper for a few hours.' },
  rush: { title: 'Tag rush', note: 'Your daily tag rush is ready.' },
}

/** What the browser says about notifications: 'unsupported' when it has none at all. */
export type Permission = 'granted' | 'denied' | 'default' | 'unsupported'

export function currentPermission(): Permission {
  return typeof Notification === 'undefined' ? 'unsupported' : (Notification.permission as Permission)
}

/** Ask the browser. Resolves what it answered ('default' = the question was closed without an answer). */
export async function askPermission(): Promise<Permission> {
  if (typeof Notification === 'undefined') return 'unsupported'
  try { return (await Notification.requestPermission()) as Permission } catch { return 'denied' }
}

/** May a switch go on with this answer, and what is said when it may not? */
export function permissionVerdict(p: Permission): { ok: boolean; text: string } {
  if (p === 'granted') return { ok: true, text: '' }
  if (p === 'unsupported') return { ok: false, text: 'This browser cannot show system notifications, so the switch stays off.' }
  if (p === 'denied') return { ok: false, text: 'The browser does not allow notifications for this app, so the switch stays off. Allow them in the browser\'s site settings, then switch it on again.' }
  return { ok: false, text: 'The browser\'s question was closed without an answer, so the switch stays off. Switch it on again to be asked once more.' }
}

/** Is any switch on? */
export const anyOn = (s: NotifySettings): boolean => Object.values(s).some(Boolean)

/**
 * The line under the switches: what is on, and what stands in the way. Notifications that are
 * switched on but not allowed by the browser are said to be silent, never passed over.
 */
export function notifyStatusText(s: NotifySettings, p: Permission): string {
  const on = Object.values(s).filter(Boolean).length
  if (!on) return 'All notifications are off. The app never notifies you unless you switch a kind on here.'
  if (p !== 'granted') return `${on} ${on === 1 ? 'kind is' : 'kinds are'} switched on, but the browser does not allow notifications for this app: nothing is sent until you allow them in its site settings.`
  return `${on} ${on === 1 ? 'kind is' : 'kinds are'} switched on. A notification comes only while the app is open and not in front, once for each thing.`
}
