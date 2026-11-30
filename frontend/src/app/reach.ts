/**
 * Reaching the player when the page is not in front (v0.10.0), and the play log's heartbeat.
 *
 * - One heartbeat timer for the whole app: `POST /play/heartbeat {visible}` every
 *   `heartbeat_seconds` and whenever the page comes to the front or leaves it. None while the
 *   server is down.
 * - The announcements (`GET /play/announcements`) are polled once a minute and at the moment the
 *   next one becomes due. The window title carries the count of those that are due
 *   ("(2) Home · Media Collection Organizer") and the tab's icon gets a dot.
 * - A system notification is sent only for a kind the player switched on (the server marks those
 *   items `notify`), once per announcement id (remembered in this browser), and never while the
 *   page is in front. Clicking it brings the app to the front and goes to the item's place.
 *
 * Everything that decides something is a pure function here, so it is tested without a browser.
 */

import { fetchAnnouncements, sendHeartbeat, type Announcement } from '../data/retentionApi.ts'
import { getState } from '../data/store.ts'
import { onServerState, type ServerState } from '../lifecycle.ts'
import { setTitleCount } from './router.ts'

// ---------------------------------------------------------------- pure rules

/** The announcements whose moment has come and that have not ended. */
export function dueItems(items: Announcement[], now: number): Announcement[] {
  return items.filter((a) => {
    const at = Date.parse(a.at)
    const until = a.until ? Date.parse(a.until) : NaN
    return Number.isFinite(at) && at <= now && !(Number.isFinite(until) && until <= now)
  })
}

/**
 * Which announcements get a system notification now, and which ids are remembered as shown.
 *
 * In front: none is sent (the app itself shows what waits), and everything due counts as shown,
 * so it is not sent later either. Not in front: one for every due item of a switched-on kind that
 * was not shown before.
 */
export function pickNotifications(
  items: Announcement[], shown: ReadonlySet<string>, now: number, inFront: boolean,
): { send: Announcement[]; mark: string[] } {
  const fresh = dueItems(items, now).filter((a) => !shown.has(a.id))
  if (inFront) return { send: [], mark: fresh.map((a) => a.id) }
  const send = fresh.filter((a) => a.notify)
  return { send, mark: send.map((a) => a.id) }
}

/** Milliseconds until the next announcement becomes due, or null when none lies ahead. */
export function nextDueIn(items: Announcement[], now: number): number | null {
  const ahead = items.map((a) => Date.parse(a.at)).filter((t) => Number.isFinite(t) && t > now)
  return ahead.length ? Math.min(...ahead) - now : null
}

export const POLL_MS = 60_000
/** A little after the announced moment, so the server has passed it too. */
export const DUE_GRACE_MS = 1500
const MAX_TIMEOUT_MS = 2 ** 31 - 1

/** When to ask for the announcements again: at the next due moment, at the latest after a minute. */
export function nextPollIn(items: Announcement[], now: number): number {
  const due = nextDueIn(items, now)
  return due === null ? POLL_MS : Math.max(1000, Math.min(POLL_MS, due + DUE_GRACE_MS))
}

/** The heartbeat's pause in milliseconds: what the server asks for, never under 5 s, 30 s when unknown. */
export function heartbeatMs(seconds: number | undefined | null): number {
  const s = Number(seconds)
  return Math.min(MAX_TIMEOUT_MS, Math.max(5, Number.isFinite(s) && s > 0 ? s : 30) * 1000)
}

/** Does the heartbeat run? Only while the server answers. */
export function heartbeatRuns(server: ServerState): boolean {
  return server === 'online'
}

/** The tab icon with a dot: the icon's own SVG with a circle in the top right corner. '' when it is not an SVG. */
export function dotIcon(svg: string): string {
  const close = svg.lastIndexOf('</svg>')
  if (close < 0) return ''
  const box = /viewBox="([\d.\s-]+)"/.exec(svg)?.[1].trim().split(/\s+/).map(Number) ?? [0, 0, 48, 48]
  const [x, y, w, h] = box.length === 4 && box.every(Number.isFinite) ? box : [0, 0, 48, 48]
  const r = Math.min(w, h) * 0.24
  const dot = `<circle cx="${x + w - r}" cy="${y + r}" r="${r}" fill="#f87171" stroke="#0d1020" stroke-width="${r * 0.25}"/>`
  return svg.slice(0, close) + dot + svg.slice(close)
}

// ---------------------------------------------------------------- what was already notified (per browser)

const SHOWN_KEY = 'mco.notify.shown'

export function loadShown(store: Pick<Storage, 'getItem'> | undefined = safeStorage()): Set<string> {
  try { return new Set(JSON.parse(store?.getItem(SHOWN_KEY) ?? '[]') as string[]) } catch { return new Set() }
}

export function saveShown(ids: ReadonlySet<string>, store: Pick<Storage, 'setItem'> | undefined = safeStorage()): void {
  try { store?.setItem(SHOWN_KEY, JSON.stringify([...ids].slice(-200))) } catch { /* private mode: it is asked again after a reload */ }
}

function safeStorage(): Storage | undefined {
  try { return globalThis.localStorage } catch { return undefined }
}

// ---------------------------------------------------------------- welcome back: told by the heartbeat

type Listener = () => void
const welcomeListeners = new Set<Listener>()
let welcomeDue = false

/** The heartbeat said a welcome back is due (the player returned after days away). */
export function onWelcomeBack(fn: Listener): () => void {
  welcomeListeners.add(fn)
  return () => welcomeListeners.delete(fn)
}
export const isWelcomeDue = (): boolean => welcomeDue
export function setWelcomeDue(due: boolean): void {
  const was = welcomeDue
  welcomeDue = due
  if (due && !was) welcomeListeners.forEach((fn) => fn())
}

// ---------------------------------------------------------------- the running part

/** Is the page in front: visible and holding the focus? */
export function pageInFront(doc: Pick<Document, 'visibilityState' | 'hasFocus'> = document): boolean {
  return doc.visibilityState === 'visible' && doc.hasFocus()
}

/** Go where a notification points: bring the window forward and open the place. */
function follow(href: string): void {
  try { window.focus() } catch { /* not allowed everywhere */ }
  if (href.startsWith('#')) location.hash = href
}

let announcementsNow: Announcement[] = []
const itemListeners = new Set<(items: Announcement[]) => void>()

/** The latest announcements (for pages that list what waits). Called with every poll. */
export function onAnnouncements(fn: (items: Announcement[]) => void): () => void {
  itemListeners.add(fn)
  return () => itemListeners.delete(fn)
}

let pollNow: () => void = () => {}
/** Ask for the announcements now (after a switch on the Player page changed what is notified). */
export function refreshAnnouncements(): void { pollNow() }

/** Start the heartbeat and the announcements. Call once, after the first data is loaded. */
export function startReach(): void {
  let server: ServerState = 'connecting'
  let beatTimer: ReturnType<typeof setTimeout> | undefined
  let pollTimer: ReturnType<typeof setTimeout> | undefined
  let beatMs = heartbeatMs(getState().play.heartbeatSeconds)
  let icon: { plain: string; dot: string } | null = null
  let dotted = false
  const shown = loadShown()

  // ---- heartbeat: one timer ----
  const beat = async () => {
    if (beatTimer !== undefined) clearTimeout(beatTimer)
    beatTimer = undefined
    if (!heartbeatRuns(server)) return // no timer while the server is down: it starts again when it answers
    try {
      const r = await sendHeartbeat(document.visibilityState === 'visible')
      beatMs = heartbeatMs(r.heartbeat_seconds)
      if (r.welcome_back) setWelcomeDue(true)
    } catch { /* the presence socket notices a server that is gone */ }
    if (heartbeatRuns(server) && beatTimer === undefined) beatTimer = setTimeout(() => void beat(), beatMs)
  }

  // ---- the tab's icon ----
  const setDot = (on: boolean) => {
    if (on === dotted) return
    dotted = on
    const link = document.querySelector<HTMLLinkElement>('link[rel="icon"]')
    if (!link) return
    if (icon) { link.href = on ? icon.dot : icon.plain; return }
    const plain = link.href
    fetch(plain).then((r) => (r.ok ? r.text() : '')).then((svg) => {
      const withDot = dotIcon(svg)
      if (!withDot) return
      icon = { plain, dot: `data:image/svg+xml,${encodeURIComponent(withDot)}` }
      link.href = dotted ? icon.dot : icon.plain
    }).catch(() => { /* the title still carries the count */ })
  }

  // ---- announcements ----
  const apply = () => {
    const now = Date.now()
    const due = dueItems(announcementsNow, now)
    setTitleCount(due.length)
    setDot(due.length > 0)
    const { send, mark } = pickNotifications(announcementsNow, shown, now, pageInFront())
    const allowed = typeof Notification !== 'undefined' && Notification.permission === 'granted'
    for (const a of send) {
      if (!allowed) continue
      try {
        const n = new Notification(a.title, { body: a.text, tag: a.id })
        n.onclick = () => { follow(a.href); n.close() }
      } catch { /* a browser that refuses: the title and the app still say it */ }
    }
    // Without permission nothing was sent, so nothing is remembered as sent.
    const remember = allowed || pageInFront() ? mark : []
    if (remember.length) { remember.forEach((id) => shown.add(id)); saveShown(shown) }
    itemListeners.forEach((fn) => fn(announcementsNow))
  }

  const poll = async () => {
    if (pollTimer !== undefined) clearTimeout(pollTimer)
    pollTimer = undefined
    if (!heartbeatRuns(server)) return
    try {
      announcementsNow = (await fetchAnnouncements()).items
    } catch { /* keep what is known; an item listed ahead still becomes due */ }
    apply()
    if (heartbeatRuns(server) && pollTimer === undefined) pollTimer = setTimeout(() => void poll(), nextPollIn(announcementsNow, Date.now()))
  }
  pollNow = () => void poll()

  onServerState((s) => {
    const was = heartbeatRuns(server)
    server = s
    if (heartbeatRuns(s) && !was) { void beat(); void poll() }
    if (!heartbeatRuns(s)) {
      if (beatTimer !== undefined) clearTimeout(beatTimer)
      if (pollTimer !== undefined) clearTimeout(pollTimer)
      beatTimer = pollTimer = undefined
    }
  })
  document.addEventListener('visibilitychange', () => { void beat(); apply() })
  window.addEventListener('focus', apply) // in front again: what is due counts as seen
}
