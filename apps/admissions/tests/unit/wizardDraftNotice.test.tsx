/**
 * fixall F2.9, the task 35.1 sign-off pack's first note: "Draft restored successfully"
 * covered the top of every wizard screen.
 *
 * The wizard raised it as a toast on every resume, and the toast layer is fixed to the
 * top of the viewport (over the step heading at 390x844, over the Still needed heading
 * at 1440x900). It is now a line in the page's flow (`WizardDraftNotice`), dismissible
 * and announced. jsdom lays nothing out, so "covers nothing" is measured in a real
 * browser by `student-wizard-mobile.spec.ts`; this file pins what the DOM can answer.
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { WizardDraftNotice } from '@/pages/student/applicationWizard/components/WizardDraftNotice'

const read = (path: string) => readFileSync(resolve(process.cwd(), path), 'utf8')

afterEach(() => cleanup())

describe('the draft-restored message is a line in the page (fixall F2.9)', () => {
  it('shows the words with an icon in the page flow, and a 44 px control dismisses it', () => {
    const onDismiss = vi.fn()
    render(<WizardDraftNotice message="Draft restored successfully" onDismiss={onDismiss} />)

    const notice = screen.getByTestId('wizard-draft-notice')
    expect(notice.textContent).toContain('Draft restored successfully')
    // In the flow: nothing about it is anchored to the viewport.
    expect(notice.className).not.toMatch(/\b(fixed|absolute|sticky)\b/)
    expect(notice.querySelector('svg[aria-hidden="true"]')).toBeTruthy()

    const dismiss = screen.getByRole('button', { name: 'Dismiss this message' })
    expect(dismiss.className).toMatch(/\bmin-h-touch\b/)
    expect(dismiss.className).toMatch(/\bmin-w-touch\b/)
    fireEvent.click(dismiss)
    expect(onDismiss).toHaveBeenCalledTimes(1)
  })

  it('announces it through a polite region that is in the page before the words arrive', () => {
    const { rerender } = render(<WizardDraftNotice message={null} onDismiss={() => {}} />)
    const region = screen.getByTestId('wizard-draft-notice-announcer')
    expect(region.getAttribute('role')).toBe('status')
    expect(region.getAttribute('aria-live')).toBe('polite')
    expect(region.textContent).toBe('')
    expect(screen.queryByTestId('wizard-draft-notice')).toBeNull()

    rerender(<WizardDraftNotice message="Draft restored successfully" onDismiss={() => {}} />)
    expect(screen.getByTestId('wizard-draft-notice-announcer')).toBe(region)
    expect(region.textContent).toBe('Draft restored successfully')
    // The visible line is not a second live region, so it is read once.
    const notice = screen.getByTestId('wizard-draft-notice')
    expect(notice.getAttribute('aria-live')).toBeNull()
    expect(notice.querySelector('[aria-live]')).toBeNull()
  })

  it('is what the wizard shows for a restored or chosen draft, instead of a toast', () => {
    const controller = read('src/pages/student/applicationWizard/hooks/useWizardController.ts')
    // The loader's only success message is "Draft restored successfully" and the
    // picker's is "Draft loaded successfully": both go to the in-page notice.
    expect(controller.match(/showSuccess: showDraftNotice/g)).toHaveLength(2)
    const page = read('src/pages/student/applicationWizard/index.tsx')
    expect(page).toContain('<WizardDraftNotice')
    expect(page).toMatch(/message=\{draftNotice\}/)
  })
})
