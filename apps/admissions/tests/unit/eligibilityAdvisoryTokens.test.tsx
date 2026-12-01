/**
 * fixall F2.9, the task 35.1 sign-off pack's second note: the Education step's
 * eligibility advisory used violet text for the regulatory body ("GNC/NMCZ") and for
 * the "Alternative Entry Routes" list, and held tinted boxes inside its tinted panel,
 * which sits inside the step's card. One of them set its words in
 * `text-primary-foreground` (white) on a near-white tint, and opened with a "✓" glyph.
 *
 * Now: no purple, nothing tinted inside the tinted panel (chips are outlined), the
 * status icon uses the status-tone map and sits beside the "Eligible"/"Advisory"
 * heading, and every word is `text-foreground` or the heading's existing colour.
 */
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import { EligibilityNotification } from '@/components/application/EligibilityNotification'
import type { EligibilityResult } from '@/lib/eligibilityEngine'

afterEach(() => cleanup())

const ADVISORY: EligibilityResult = {
  eligible: false,
  canProceed: true,
  message: 'Your grades are below the usual entry level for this programme.',
  score: 58,
  regulatoryBody: 'GNC/NMCZ',
  competitivenessLevel: 'Minimum',
  recommendations: ['Consider retaking Mathematics.'],
  alternativePathways: ['Certificate entry, then a bridging course.'],
}

function classesOf(root: Element): string[] {
  return [root, ...Array.from(root.querySelectorAll('*'))].map((el) => el.getAttribute('class') ?? '')
}

describe('the eligibility advisory uses the status tokens (fixall F2.9)', () => {
  it('has no purple anywhere and no tinted box inside its tinted panel', () => {
    render(<EligibilityNotification eligibility={ADVISORY} programName="Registered Nursing" />)
    const panel = screen.getByTestId('eligibility-notification')

    for (const cls of classesOf(panel)) {
      expect(cls, 'no purple or violet utility').not.toMatch(/purple|violet|fuchsia/)
    }
    // The panel is the one tinted surface; nothing inside it carries a background.
    expect(panel.className).toMatch(/\bbg-warning\/10\b/)
    for (const el of Array.from(panel.querySelectorAll('*'))) {
      expect(el.getAttribute('class') ?? '', 'nothing inside the panel is tinted').not.toMatch(/(^|\s)bg-/)
    }
    // The regulatory body and the routes are still said, in the label colour.
    expect(screen.getByText('GNC/NMCZ').className).toMatch(/\btext-foreground\b/)
    expect(screen.getByText('Alternative Entry Routes:').className).toMatch(/\btext-foreground\b/)
  })

  it('pairs the status with its heading and a status-tone icon, and sets no white text on the tint', () => {
    render(<EligibilityNotification eligibility={ADVISORY} />)
    const panel = screen.getByTestId('eligibility-notification')
    expect(screen.getByRole('heading', { level: 3 }).textContent).toMatch(/^Advisory/)
    const statusIcon = panel.querySelector('svg')
    expect(statusIcon?.getAttribute('class')).toMatch(/\btext-warning\b/)
    expect(statusIcon?.getAttribute('aria-hidden')).toBe('true')

    const proceed = screen.getByText('You can still proceed with your application')
    expect(panel.textContent).not.toContain('✓')
    for (const cls of classesOf(panel)) {
      expect(cls, 'no white-on-tint text').not.toMatch(/\btext-primary-foreground\b/)
    }
    expect(proceed.closest('[class*="text-foreground"]')).toBeTruthy()
  })

  it('uses the success tone for an eligible result', () => {
    render(<EligibilityNotification eligibility={{ ...ADVISORY, eligible: true }} />)
    const panel = screen.getByTestId('eligibility-notification')
    expect(panel.className).toMatch(/\bbg-success\/10\b/)
    expect(panel.querySelector('svg')?.getAttribute('class')).toMatch(/\btext-success\b/)
    expect(screen.getByRole('heading', { level: 3 }).textContent).toMatch(/^Eligible/)
  })
})
