/**
 * The streak in the top bar (v0.10.0): a flame with the day count, always there. At risk (it is
 * late and today's check-in is missing) it changes its look and says why. A click opens a small
 * panel: the next streak reward and in how many days, the freezes held, and what a missed day costs.
 */

import '../pages/retention.css'
import { esc } from '../cards/card.ts'
import { getState, subscribe } from '../data/store.ts'
import { freezesHTML } from '../pages/chase.ts'
import { flameLabel, streakLines } from '../ui/retentionText.ts'

/** The panel's content. */
export function streakPanelHTML(days: number, s: ReturnType<typeof getState>['wallet']['streak'], canCheckIn: boolean): string {
  return `
    <header class="streak-pop-head">
      <span class="streak-pop-flame" aria-hidden="true">🔥</span>
      <b id="streak-pop-title">${days > 0 ? `Day ${days} of your streak` : 'No streak yet'}</b>
      ${freezesHTML(s)}
      <button class="icon-btn" type="button" data-streak-close aria-label="Close">✕</button>
    </header>
    <ul class="streak-pop-lines">${streakLines(days, s).map((l) => `<li>${esc(l)}</li>`).join('')}</ul>
    ${canCheckIn ? '<a class="btn" href="#/home" data-streak-go>Check in on Home</a>' : ''}`
}

export function initStreak(button: HTMLButtonElement): void {
  const daysEl = button.querySelector<HTMLElement>('[data-el="streak-days"]')!
  const riskEl = button.querySelector<HTMLElement>('[data-el="streak-risk"]')!
  const pop = document.createElement('div')
  pop.className = 'streak-pop'
  pop.id = 'streak-pop'
  pop.setAttribute('role', 'dialog')
  pop.setAttribute('aria-labelledby', 'streak-pop-title')
  pop.tabIndex = -1
  pop.hidden = true
  document.body.append(pop)
  button.setAttribute('aria-controls', pop.id)
  let open = false
  let key = ''

  const place = () => {
    const r = button.getBoundingClientRect()
    const width = Math.min(340, window.innerWidth - 16)
    pop.style.width = `${width}px`
    pop.style.top = `${Math.round(r.bottom + 8)}px`
    pop.style.left = `${Math.round(Math.max(8, Math.min(r.left + r.width / 2 - width / 2, window.innerWidth - width - 8)))}px`
  }

  const draw = () => {
    const w = getState().wallet
    // The wallet names today's free pack; the pack a long streak upgrades it to comes from the rules.
    pop.innerHTML = streakPanelHTML(w.streakDays, { ...w.streak, dailyPack: getState().streakPack }, w.canCheckIn)
  }

  const setOpen = (next: boolean, refocus = true) => {
    if (open === next) return
    open = next
    pop.hidden = !open
    button.setAttribute('aria-expanded', String(open))
    if (open) { draw(); place(); pop.focus({ preventScroll: true }) } else if (refocus) button.focus({ preventScroll: true })
  }

  const sync = () => {
    const w = getState().wallet
    const next = `${w.streakDays}:${w.streak.atRisk}:${w.streak.checkedInToday}:${w.streak.freezes}:${w.streak.nextReward?.inDays}:${w.canCheckIn}`
    if (next === key) return
    key = next
    daysEl.textContent = w.streakDays.toLocaleString()
    button.classList.toggle('is-risk', w.streak.atRisk)
    button.classList.toggle('is-open-today', !w.streak.checkedInToday && !w.streak.atRisk)
    button.classList.toggle('is-cold', w.streakDays === 0)
    riskEl.hidden = !w.streak.atRisk
    const label = flameLabel(w.streakDays, w.streak)
    button.title = `${label}. Click for the next reward and your freezes.`
    button.setAttribute('aria-label', label)
    if (open) draw()
  }

  button.addEventListener('click', () => setOpen(!open))
  pop.addEventListener('click', (e) => {
    const t = e.target as HTMLElement
    if (t.closest('[data-streak-close]')) setOpen(false)
    else if (t.closest('[data-streak-go]')) setOpen(false, false)
  })
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && open) { e.stopPropagation(); setOpen(false) } }, true)
  document.addEventListener('click', (e) => {
    if (open && !(e.target as HTMLElement).closest?.('.streak-pop, #streak')) setOpen(false, false)
  })
  window.addEventListener('resize', () => { if (open) place() })
  window.addEventListener('hashchange', () => setOpen(false, false))
  subscribe(sync)
  sync()
}
