import { describe, expect, it } from 'vitest'
import { inOwnWindow, STOP_DIALOG, stoppedText } from './shell.ts'

describe('the app in its own window', () => {
  it('is only the case when the server says so', () => {
    expect(inOwnWindow({ window: true })).toBe(true)
    expect(inOwnWindow({ window: false })).toBe(false)
    expect(inOwnWindow({})).toBe(false) // a server from before v0.10.0, or a browser tab
    expect(inOwnWindow(undefined)).toBe(false)
  })
  it('the stopped message names a window there and a tab elsewhere, and no file to start (it can be the one-file app)', () => {
    expect(stoppedText(true)).toContain('close this window')
    expect(stoppedText(false)).toContain('close this tab')
    for (const own of [true, false]) {
      expect(stoppedText(own)).not.toContain('start.bat')
      expect(stoppedText(own)).toContain('Start the app again')
    }
  })
  it('the Stop question is true for the one-file app, the window and a browser tab', () => {
    const all = `${STOP_DIALOG.title} ${STOP_DIALOG.text} ${STOP_DIALOG.confirm}`
    expect(all).not.toMatch(/start\.bat|server|tab|window/i)
    expect(STOP_DIALOG.text).toContain('Your collection is saved')
  })
})
