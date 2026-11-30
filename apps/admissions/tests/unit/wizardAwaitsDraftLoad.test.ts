/**
 * The wizard waits for the load its address asks for (fixall F2.8, finding W2-R2-3).
 *
 * The loader starts only once the draft list has arrived, so for every intent that
 * hydrates something the wizard showed its empty steps first and the skeleton only
 * when the load began, unmounting and remounting every step and the Still needed
 * panel. The wizard now shows the skeleton until that first load has ended; a fresh
 * start renders at once. The browser proof is
 * `harness-e2e/required/student-wizard-mobile.spec.ts`, "mounts the Still needed
 * panel, the progress summary and the action bar once while a draft opens".
 */
import { describe, expect, it } from 'vitest'
import {
  parseWizardDraftIntent,
  wizardAwaitsDraftLoad,
} from '@/pages/student/applicationWizard/hooks/wizard/useWizardDraftLoader'

describe('wizardAwaitsDraftLoad', () => {
  it.each([
    ['?mode=resume&draftId=app-1', 'resume'],
    ['', 'auto'],
    ['?localDraft=true', 'local'],
  ])('waits for %s (%s) until the draft has loaded', (search, mode) => {
    const intent = parseWizardDraftIntent(search)
    expect(intent.mode).toBe(mode)
    expect(wizardAwaitsDraftLoad(false, intent.mode)).toBe(true)
    expect(wizardAwaitsDraftLoad(true, intent.mode)).toBe(false)
  })

  it.each(['?mode=new', '?new=true', '?fresh=1'])('never waits for a fresh start (%s)', (search) => {
    const intent = parseWizardDraftIntent(search)
    expect(intent.mode).toBe('new')
    expect(wizardAwaitsDraftLoad(false, intent.mode)).toBe(false)
    expect(wizardAwaitsDraftLoad(true, intent.mode)).toBe(false)
  })
})
