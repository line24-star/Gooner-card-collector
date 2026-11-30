/**
 * The ladder of the day (v0.10.0), on Home and on Packs: two tracks of the same weight, packs
 * opened and tags added. Each step shows its target, how far the day is, what it pays, and a
 * Claim button once it is reached. Every step is a row of a fixed height, so a claim changes
 * nothing around it.
 */

import './ladder.css'
import { esc } from '../cards/card.ts'
import { ApiError } from '../data/api.ts'
import { rewardText } from '../data/economyApi.ts'
import { claimLadderStep, fetchLadder, type Ladder, type LadderStep } from '../data/retentionApi.ts'
import { getState, refreshWallet } from '../data/store.ts'
import { play } from '../fx/sound.ts'
import { countdownText } from '../ui/countdown.ts'
import { ladderClaimLine, ladderLine, stepState, tagsBlockedText, trackText } from '../ui/retentionText.ts'
import { toast } from '../ui/toast.ts'

const TRACKS: { kind: LadderStep['kind']; icon: string; title: string; unit: [string, string]; href: string; go: string }[] = [
  { kind: 'packs', icon: '✦', title: 'Packs opened', unit: ['pack', 'packs'], href: '#/packs', go: 'Open packs' },
  { kind: 'tags', icon: '#', title: 'Tags added', unit: ['tag', 'tags'], href: '#/organize', go: 'Tag cards' },
]

function stepHTML(s: LadderStep, unit: [string, string]): string {
  const state = stepState(s)
  const what = `${s.target.toLocaleString()} ${s.target === 1 ? unit[0] : unit[1]}`
  const reward = rewardText(s.reward)
  const action = state === 'claimed'
    ? '<span class="ladder-done">✓ Claimed</span>'
    : state === 'ready'
      ? `<button class="btn" type="button" data-ladder="${esc(s.id)}" aria-label="Claim ${esc(reward)} for ${esc(what)} today">Claim</button>`
      : `<span class="ladder-left">${Math.min(s.progress, s.target).toLocaleString()}/${s.target.toLocaleString()}</span>`
  return `<li class="ladder-step is-${state}">
    <span class="ladder-rung" aria-hidden="true">${state === 'claimed' ? '✓' : state === 'ready' ? '★' : ''}</span>
    <span class="ladder-what"><b>${esc(what)}</b><span class="muted">${esc(reward)}</span></span>
    <span class="ladder-act">${action}</span>
  </li>`
}

/** Both tracks, the time left today, and why the tag steps stand still when they do. */
export function ladderHTML(l: Ladder, now = Date.now()): string {
  const blocked = tagsBlockedText(l)
  const tracks = TRACKS.map((t) => {
    const steps = l.steps.filter((s) => s.kind === t.kind).sort((a, b) => a.target - b.target)
    if (!steps.length) return ''
    const done = t.kind === 'packs' ? l.packs_today : l.tags_today
    const next = ladderLine(l, t.kind)
    return `<div class="ladder-track ladder-${t.kind}" role="group" aria-label="${esc(t.title)} today">
      <div class="ladder-track-head">
        <span class="ladder-icon" aria-hidden="true">${t.icon}</span>
        <b>${esc(t.title)}</b>
        <a class="ladder-go" href="${t.href}">${esc(t.go)}</a>
      </div>
      <p class="ladder-count muted">${esc(trackText(t.kind, done))}${next ? ` · <span class="ladder-next">${esc(next)}</span>` : ' · every step of this track is reached today'}</p>
      <ol class="ladder-steps">${steps.map((s) => stepHTML(s, t.unit)).join('')}</ol>
      ${t.kind === 'tags' && blocked ? `<p class="ladder-blocked">${esc(blocked)}</p>` : ''}
    </div>`
  }).join('')
  return `<section class="panel ladder" data-tour="ladder" aria-label="Today's ladder" tabindex="-1">
    <div class="chase-head"><h3>Today's ladder</h3><span class="muted ladder-clock">starts again in <b data-countdown="${esc(l.ends_at)}">${countdownText(l.ends_at, now)}</b></span></div>
    <div class="ladder-tracks">${tracks}</div>
    <p class="muted chase-foot">Every step pays sealed packs. Packs won here do not count for the ladder.</p>
  </section>`
}

/**
 * Draw the ladder into `el` and handle its claims. A claim redraws the panel in place from the
 * answer (no reload in between, so nothing collapses). Resolves the ladder, or null when it could
 * not be loaded (the element then stays as it was).
 */
export async function renderLadder(el: HTMLElement, onChange?: (l: Ladder) => void): Promise<Ladder | null> {
  let data: Ladder
  try { data = await fetchLadder() } catch { return null }
  const draw = () => { el.innerHTML = ladderHTML(data) }
  draw()
  el.onclick = async (e) => {
    const btn = (e.target as HTMLElement).closest<HTMLButtonElement>('[data-ladder]')
    if (!btn || btn.disabled) return
    btn.disabled = true
    const id = btn.dataset.ladder!
    try {
      const r = await claimLadderStep(id)
      getState().wallet.inventory = r.inventory
      play('coin')
      toast(`Ladder step: +${rewardText(r.packs)}`, { kind: 'good', action: { label: 'Open a pack', href: '#/packs' } })
      data = { ...r.ladder, tags_possible: data.tags_possible } // a claim's answer does not carry it
      await refreshWallet().catch(() => {})
    } catch (err) {
      if (!(err instanceof ApiError && err.status === 409)) { btn.disabled = false; toast(err instanceof Error ? err.message : 'Could not claim the step. Try again.', { kind: 'warn' }); return }
      try { data = await fetchLadder() } catch { /* keep what is shown */ }
    }
    draw()
    // The keyboard goes to the next step that can be claimed, else stays on the panel.
    ;(el.querySelector<HTMLElement>('[data-ladder]') ?? el.querySelector<HTMLElement>('.ladder'))?.focus({ preventScroll: true })
    onChange?.(data)
  }
  return data
}

/**
 * One line for after a pack and for the batch-done screen in Organize: a step that waits to be
 * claimed first, then the distance to the next step of the track that was just played (the other
 * track when that one has no step left). '' when the ladder has nothing more to say today.
 */
export function ladderHint(l: Ladder, played: LadderStep['kind']): string {
  const other: LadderStep['kind'] = played === 'packs' ? 'tags' : 'packs'
  const next = ladderLine(l, played) || (other === 'tags' && tagsBlockedText(l) ? '' : ladderLine(l, other))
  return [ladderClaimLine(l), next].filter(Boolean).join(' · ')
}

/** Fetch the ladder and make the line. '' on any failure: the line is an extra, never an error. */
export async function fetchLadderHint(played: LadderStep['kind']): Promise<string> {
  try { return ladderHint(await fetchLadder(), played) } catch { return '' }
}
