/**
 * Welcome back (v0.10.0): after days away, a panel on top of Home (never a dialog that blocks)
 * says what changed meanwhile (the collection's value then and now, the top cards that moved,
 * each one opening its card panel), what waits (sealed packs, free packs, an offer, rewards to
 * claim, the streak's state), and offers one main button: the best next action. Dismissing it or
 * acting on it tells the server, so it is shown once per return.
 */

import './retention.css'
import { esc } from '../cards/card.ts'
import { visualFor } from '../cards/treatments.ts'
import { isWelcomeDue, onWelcomeBack, setWelcomeDue } from '../app/reach.ts'
import { valueChangeText } from '../app/shell.ts'
import { ackWelcomeBack, fetchWelcomeBack, type WelcomeBack } from '../data/retentionApi.ts'
import { outcomeFromApi } from '../data/store.ts'
import { pendingText } from '../ui/retentionText.ts'
import { openInspect } from './inspect.ts'

export interface WelcomeAction {
  kind: 'checkin' | 'open' | 'free' | 'claim' | 'offer' | 'shop'
  label: string
  /** For `open`: the pack kind with the most sealed packs. */
  packId?: string
}

const plural = (n: number, one: string, many = `${one}s`) => (n === 1 ? one : many)

/**
 * The one main button. The check-in first (it is quick, it has a deadline and it unlocks the free
 * pack), then opening a sealed pack, then a free pack to claim, then rewards to claim, then a
 * collector's offer, and with none of these the shop.
 */
export function welcomeAction(w: Pick<WelcomeBack, 'sealed_packs' | 'sealed_total' | 'free_packs' | 'claimable' | 'offer' | 'streak'>): WelcomeAction {
  if (w.streak.checked_in_today === false) return { kind: 'checkin', label: "Do today's check-in" }
  if (w.sealed_total > 0) {
    const packId = Object.entries(w.sealed_packs).sort((a, b) => b[1] - a[1])[0]?.[0]
    return { kind: 'open', label: `Open a pack · ${w.sealed_total.toLocaleString()} sealed`, packId }
  }
  if (w.free_packs > 0) return { kind: 'free', label: w.free_packs === 1 ? 'Claim your free pack' : `Claim your ${w.free_packs} free packs` }
  if (w.claimable.total > 0) return { kind: 'claim', label: `Claim ${w.claimable.total.toLocaleString()} ${plural(w.claimable.total, 'reward')}` }
  if (w.offer) return { kind: 'offer', label: "See the collector's offer" }
  return { kind: 'shop', label: 'To the pack shop' }
}

/** "3 days", "2 weeks": how long the player was away, in whole units. */
export function awayText(days: number): string {
  if (days >= 14) { const w = Math.floor(days / 7); return `${w} weeks` }
  return `${days} ${plural(days, 'day')}`
}

/** What waits, one line each, the most pressing first. Never empty: the shop is always there. */
export function waitingLines(w: Pick<WelcomeBack, 'sealed_total' | 'free_packs' | 'claimable' | 'offer' | 'streak'>): string[] {
  const out: string[] = []
  const st = w.streak
  const days = st.streak_days ?? 0
  if (st.checked_in_today === false) out.push(`🔥 Check-in: ${pendingText(outcomeFromApi(st.streak_pending), days)}`)
  else out.push(`🔥 Day ${days} of your streak, checked in today`)
  if (w.sealed_total > 0) out.push(`✦ ${w.sealed_total.toLocaleString()} sealed ${plural(w.sealed_total, 'pack')} to open`)
  if (w.free_packs > 0) out.push(`🎁 ${w.free_packs} free ${plural(w.free_packs, 'pack')} to claim`)
  else if (st.checked_in_today === false) out.push("🎁 Today's free pack, after the check-in")
  if (w.offer) out.push(`🤝 A collector offers 🪙 ${w.offer.price.toLocaleString()} for one of your cards`)
  const c = w.claimable
  const kinds = [
    c.goals ? `${c.goals} ${plural(c.goals, 'goal')}` : '', c.milestones ? `${c.milestones} ${plural(c.milestones, 'milestone')}` : '',
    c.mastery_levels ? `${c.mastery_levels} collector ${plural(c.mastery_levels, 'level')}` : '', c.sets ? `${c.sets} set ${plural(c.sets, 'reward')}` : '',
    c.ladder ? `${c.ladder} ladder ${plural(c.ladder, 'step')}` : '',
  ].filter(Boolean)
  if (kinds.length) out.push(`★ To claim: ${kinds.join(', ')}`)
  return out
}

/** "🪙 1,200 then, 🪙 1,320 now" with the change; or the line for a collection that did not move. */
export function valueLine(w: Pick<WelcomeBack, 'value_then' | 'value_now' | 'value_change' | 'value_coins'>): string {
  if (w.value_then === 0 && w.value_now === 0) return 'You hold no cards yet: every card comes out of a pack.'
  const moved = Math.abs(w.value_change) < 0.0005
    ? 'It did not move.'
    : `${valueChangeText(w.value_change)} (${w.value_coins > 0 ? '+' : '−'}${Math.abs(w.value_coins).toLocaleString()} coins).`
  return `Your collection was worth 🪙 ${w.value_then.toLocaleString()} when you left and is worth 🪙 ${w.value_now.toLocaleString()} now. ${moved}`
}

export function welcomeHTML(w: WelcomeBack): string {
  const action = welcomeAction(w)
  const cards = w.top_cards.filter((c) => c.then !== c.now).concat(w.top_cards.filter((c) => c.then === c.now)).slice(0, 5)
  return `<section class="panel welcome" aria-labelledby="welcome-title">
    <header class="welcome-head">
      <div><h2 id="welcome-title">Welcome back</h2><span class="muted">You were away for ${esc(awayText(w.away_days))}.</span></div>
      <button class="icon-btn" type="button" data-welcome="dismiss" aria-label="Close the welcome back panel">✕</button>
    </header>
    <div class="welcome-cols">
      <div class="welcome-col">
        <h3>While you were away</h3>
        <p class="welcome-value">${esc(valueLine(w))}</p>
        ${cards.length ? `<ul class="welcome-cards" aria-label="Your most valuable cards, then and now">${cards.map((c) => {
          const dir = c.change > 0.0005 ? 'is-up' : c.change < -0.0005 ? 'is-down' : ''
          return `<li><button type="button" class="welcome-card" data-welcome-card="${c.media_id}" style="--rarity:${visualFor(c.treatment).color}" title="Open this card">
            ${c.thumb_url ? `<img src="${esc(c.thumb_url)}" alt="" loading="lazy">` : '<span class="welcome-thumb" aria-hidden="true">▶</span>'}
            <span class="welcome-card-text"><b>${esc(c.title)}</b><span class="muted"><span class="welcome-treatment">${esc(c.treatment_name)}</span> · 🪙 ${c.then.toLocaleString()} → ${c.now.toLocaleString()}</span></span>
            <span class="pill-change ${dir}">${esc(valueChangeText(c.change))}</span>
          </button></li>`
        }).join('')}</ul>` : ''}
      </div>
      <div class="welcome-col">
        <h3>Waiting for you</h3>
        <ul class="welcome-waits">${waitingLines(w).map((l) => `<li>${esc(l)}</li>`).join('')}</ul>
      </div>
    </div>
    <div class="welcome-acts">
      <button class="btn btn-main" type="button" data-welcome="act" data-kind="${action.kind}"${action.packId ? ` data-pack="${esc(action.packId)}"` : ''}>${esc(action.label)}</button>
      <button class="btn btn-ghost" type="button" data-welcome="dismiss">Not now</button>
    </div>
  </section>`
}

export interface WelcomeHooks {
  /** Open a sealed pack of this kind. */
  open: (packId: string) => void
  /** Bring today's tiles (check-in, free pack) into view and put the keyboard on the button. */
  toToday: (which: 'checkin' | 'free') => void
  /** Bring the side bar's claims into view. */
  toClaims: () => void
  openInbox: () => void
}

/**
 * Show the panel in `el` when a welcome back is due: asked once when Home opens, and again when
 * the heartbeat says so. Returns a function that stops listening.
 */
export function mountWelcome(el: HTMLElement, hooks: WelcomeHooks): () => void {
  let alive = true
  let shown = false

  const close = () => {
    shown = false
    el.innerHTML = ''
    setWelcomeDue(false)
    void ackWelcomeBack().catch(() => { /* asked again at the next visit */ })
  }

  const load = async () => {
    if (shown) return
    let data: Awaited<ReturnType<typeof fetchWelcomeBack>>
    try { data = await fetchWelcomeBack() } catch { return }
    if (!alive || !data.show || shown) return
    shown = true
    el.innerHTML = welcomeHTML(data)
  }

  el.onclick = (e) => {
    const t = e.target as HTMLElement
    const card = t.closest<HTMLElement>('[data-welcome-card]')
    if (card) return openInspect(Number(card.dataset.welcomeCard)) // looking at a card leaves the panel open
    const btn = t.closest<HTMLElement>('[data-welcome]')
    if (!btn) return
    const kind = btn.dataset.welcome === 'act' ? btn.dataset.kind : ''
    const pack = btn.dataset.pack
    close()
    if (kind === 'checkin' || kind === 'free') hooks.toToday(kind)
    else if (kind === 'open' && pack) hooks.open(pack)
    else if (kind === 'claim') hooks.toClaims()
    else if (kind === 'offer') hooks.openInbox()
    else if (kind === 'shop') location.hash = '#/packs'
  }

  const off = onWelcomeBack(() => void load())
  void load()
  if (isWelcomeDue()) void load()
  return () => { alive = false; off() }
}
