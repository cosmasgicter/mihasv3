/**
 * The mobile page header at enlarged text (fixall F2.3).
 *
 * With a 24 px root font the title read "Das…", with 32 px it was cut to "D" and the
 * profile control was drawn over it. The title is no longer truncated: it stays on the
 * header's one row while it fits beside the controls and otherwise takes a full-width
 * row below them. jsdom has no layout, so the widths are stubbed here; the browser
 * measures the result in `harness-e2e/required/mobile-header-text-scale.spec.ts`.
 */
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { MobilePageHeader, mobileHeaderNeedsTwoRows } from '@/components/ui/MobilePageHeader'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('mobileHeaderNeedsTwoRows', () => {
  it('keeps one row while the title fits', () => {
    expect(mobileHeaderNeedsTwoRows({ needed: 144, free: 166 })).toBe(false)
    expect(mobileHeaderNeedsTwoRows({ needed: 166.3, free: 166 })).toBe(false)
  })
  it('gives the title its own row when it does not', () => {
    expect(mobileHeaderNeedsTwoRows({ needed: 187, free: 36 })).toBe(true)
  })
  it('keeps one row before anything is laid out', () => {
    expect(mobileHeaderNeedsTwoRows({ needed: 0, free: 0 })).toBe(false)
  })
})

function stubLayout({ headerWidth, titleWidth, actionsWidth }: { headerWidth: number; titleWidth: number; actionsWidth: number }) {
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(function (this: HTMLElement) {
    return this.tagName === 'HEADER' ? headerWidth : 0
  })
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
    const box = (width: number, height: number) =>
      ({ top: 0, left: 0, right: width, bottom: height, width, height, x: 0, y: 0, toJSON: () => ({}) }) as DOMRect
    if (this.tagName === 'HEADER') return box(headerWidth, 64)
    if (this.parentElement?.getAttribute('aria-hidden') === 'true') return box(titleWidth, 24)
    if (this.classList.contains('col-start-1') && this.classList.contains('row-start-1')) return box(56, 44)
    if (this.classList.contains('col-start-3')) return box(actionsWidth, 44)
    return box(0, 0)
  })
}

describe('MobilePageHeader', () => {
  it('never truncates the title, and keeps the one 64 px row while it fits', () => {
    stubLayout({ headerWidth: 390, titleWidth: 80, actionsWidth: 160 })
    render(<MobilePageHeader title="Dashboard" />)
    const header = document.querySelector('header')!
    expect(header.getAttribute('data-title-layout')).toBe('one-row')
    expect(header.className).toContain('min-h-[64px]')
    expect(header.className).not.toContain('h-16')
    const title = screen.getByText('Dashboard', { selector: 'p' })
    expect(title.className).not.toMatch(/\btruncate\b/)
    expect(title.className).toContain('whitespace-nowrap')
  })

  it('moves the title to a full-width row below the controls when it does not fit', () => {
    // jsdom has no stylesheet, so the paddings read as 0: 320 - 56 (back slot) - 160
    // (actions) leaves 104 px for 187 px of title.
    stubLayout({ headerWidth: 320, titleWidth: 187, actionsWidth: 160 })
    render(<MobilePageHeader title="Dashboard" showBack onBack={() => undefined} />)
    const header = document.querySelector('header')!
    expect(header.getAttribute('data-title-layout')).toBe('two-rows')
    const title = screen.getByText('Dashboard', { selector: 'p' })
    expect(title.parentElement?.className).toContain('col-span-3')
    expect(title.parentElement?.className).toContain('row-start-2')
    // Wrapping between words, a word broken only when it is wider than the row.
    expect(title.className).toContain('break-words')
    expect(title.className).not.toContain('whitespace-nowrap')
    expect(screen.getByRole('button', { name: 'Go back' })).toBeTruthy()
  })

  it('measures on an invisible one-line copy hidden from assistive technology', () => {
    stubLayout({ headerWidth: 390, titleWidth: 80, actionsWidth: 160 })
    render(<MobilePageHeader title="Applications" scopeLabel="Platform admin · all schools" />)
    const copies = document.querySelector('header > div[aria-hidden="true"]')!
    expect(copies.className).toContain('invisible')
    expect(copies.textContent).toBe('')
    expect(Array.from(copies.children).map((copy) => copy.getAttribute('data-label'))).toEqual([
      'Applications',
      'Platform admin · all schools',
    ])
  })

  it('publishes its height for the page offset and withdraws it on unmount', () => {
    stubLayout({ headerWidth: 390, titleWidth: 80, actionsWidth: 160 })
    const { unmount } = render(<MobilePageHeader title="Dashboard" />)
    expect(document.documentElement.style.getPropertyValue('--mobile-header-measured-height')).toBe('64px')
    unmount()
    expect(document.documentElement.style.getPropertyValue('--mobile-header-measured-height')).toBe('')
  })
})
