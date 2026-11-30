import React from 'react'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, it, expect, beforeEach, vi } from 'vitest'
import { createRoot } from 'react-dom/client'
import { act } from 'react'
import { MemoryRouter } from 'react-router-dom'
import {
  BottomNavigation,
  fitBottomNavItems,
  type BottomNavItem,
} from '@/components/ui/BottomNavigation'
import {
  LayoutDashboard,
  FileText,
  CreditCard,
  Calendar,
  Bell,
  Settings,
  LogOut,
} from 'lucide-react'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const mobileItems: BottomNavItem[] = [
  { href: '/student/dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { href: '/student/application-wizard', label: 'Apply', icon: FileText },
  { href: '/student/payment', label: 'Payment', icon: CreditCard },
  { href: '/student/interview', label: 'Interview', icon: Calendar },
  { href: '/student/notifications', label: 'Notifications', icon: Bell },
  { href: '/student/settings', label: 'Profile & Settings', icon: Settings, activeMatchPaths: ['/student/settings', '/student/profile'] },
  { href: '/auth/signin', label: 'Logout', icon: LogOut, onClick: () => undefined, activeMatchPaths: [] },
]

function renderNav(width: number, route: string = '/student/dashboard') {
  Object.defineProperty(window, 'innerWidth', { writable: true, configurable: true, value: width })
  act(() => {
    window.dispatchEvent(new Event('resize'))
  })

  const container = document.createElement('div')
  document.body.appendChild(container)
  const root = createRoot(container)

  act(() => {
    root.render(
      <MemoryRouter initialEntries={[route]}>
        <BottomNavigation items={mobileItems} isAuthenticated overflowMode />
      </MemoryRouter>
    )
  })

  return {
    container,
    unmount() {
      act(() => {
        root.unmount()
      })
      container.remove()
    },
  }
}

describe('BottomNavigation mobile overflow', () => {
  beforeEach(() => {
    document.body.innerHTML = ''
  })

  /**
   * fixall F2.2 (decided 2026-11-30 under the owner's full approval): there is no
   * icon-only mode below 360 px any more. Old assertion: at 320 px the labels are
   * dropped (`textContent` does not contain "Dashboard"). New assertion: the labels
   * show at every width, and an item that has no room moves into More instead
   * (priority-plus), so a label is never the thing that gives way.
   */
  it('matches snapshot at 320px and shows the labels (no icon-only mode)', () => {
    const { container, unmount } = renderNav(320)
    expect(container.innerHTML).toMatchSnapshot()
    const row = container.querySelector('nav > div:last-child')
    expect(row?.textContent).toContain('Dashboard')
    const moreButton = container.querySelector('button[aria-label="More navigation items"]')
    expect(moreButton).not.toBeNull()
    expect(moreButton?.textContent?.trim()).toBe('More')
    unmount()
  })

  /**
   * **GATE-13.3-11** — task 13.6 remediation L6, blocking item **B8**.
   *
   * Task 13.3 scanned this bar with axe at 320 x 568 and got `link-name`
   * (serious, WCAG 2.4.4 / 4.1.2) on **all four** primary items: below 360 px
   * `iconOnly` drops the label span and nothing replaced it — no `aria-label`, and a
   * decorative icon — so every measured name was `aria-label: null, text: ""`.
   *
   * 320 px is the one width in R16.7's list under that threshold, and it is exactly
   * the width R16.1 says the student experience *"SHALL be designed at … first"*. So
   * the primary navigation stopped telling a screen-reader user where anything went,
   * at the design width.
   *
   * The three snapshots above already *contain* the fix, but a snapshot records
   * whatever is there — it cannot state a claim. This case states it: at the width
   * that failed, every item has a non-empty accessible name, and the icon and the
   * label span are hidden from the accessibility tree so that name is exactly one
   * string.
   */
  it('GATE-13.3-11: every bottom-nav item has an accessible name at 320px', () => {
    const { container, unmount } = renderNav(320)

    const items = Array.from(container.querySelectorAll('nav a, nav button'))
    expect(items.length, 'the bar should render its primary items plus More').toBe(5)

    for (const item of items) {
      const label = item.getAttribute('aria-label') ?? ''
      expect(
        label.trim().length,
        `every item needs an accessible name at 320px; got "${label}" on ${item.outerHTML.slice(0, 120)}`,
      ).toBeGreaterThan(0)
    }

    // The four links carry the item labels; the fifth control is the More button.
    const linkNames = Array.from(container.querySelectorAll('nav a')).map((a) =>
      a.getAttribute('aria-label'),
    )
    expect(linkNames).toEqual(['Dashboard', 'Apply', 'Payment', 'Interview'])

    // One name, not an icon's plus a truncated label's.
    for (const icon of Array.from(container.querySelectorAll('nav svg'))) {
      expect(icon.getAttribute('aria-hidden')).toBe('true')
    }

    unmount()
  })

  /**
   * The same claim at a width where the label *is* visible — because the fix is
   * unconditional, not a second code path that only runs under 360 px. A conditional
   * `aria-label` would pass the case above and could regress on its own.
   */
  it('GATE-13.3-11: the accessible name matches the visible label at 360px', () => {
    const { container, unmount } = renderNav(360)

    for (const link of Array.from(container.querySelectorAll('nav a'))) {
      const label = link.getAttribute('aria-label') ?? ''
      expect(label.trim().length).toBeGreaterThan(0)
      expect(link.textContent?.trim()).toBe(label)
    }

    // GATE-13.3-12: the label is at the type scale's floor, not below it.
    for (const span of Array.from(container.querySelectorAll('nav a span'))) {
      expect(span.getAttribute('class')).toContain('text-xs')
      expect(span.getAttribute('class')).not.toContain('text-[10px]')
    }

    unmount()
  })

  /**
   * Platform-simplification task 22.5 (Requirement 21.2): each item is as wide as its
   * whole label, and every item stays on screen, whatever the font and the text size.
   * The bar was a flex row of `flex-1` items whose `min-w-[44px]` replaced flexbox's
   * content minimum, so every slot was an equal share and a longer label spilled out
   * of it: the CI browser's DejaVu Sans measured "My application" at 99 px in an 83 px
   * slot. Each item now grows from a common 44 px basis, never shrinks below it and is
   * never narrower than its label.
   *
   * fixall F2.2 (decided 2026-11-30 under the owner's full approval): when the labels
   * add up to more than the bar, as they do at 150% text, the bar keeps one row and
   * moves the items that do not fit into More (priority-plus). Old assertion: the row
   * has `flex-wrap`. New assertion: the row has `flex-nowrap` and never `flex-wrap`,
   * because task 22.5's wrap stacked the student's bar three rows high at 200% text
   * (findings W2-R2-1, W2-R2-2). jsdom cannot measure layout, so this pins the
   * classes; the fit itself is `fitBottomNavItems` (below), and
   * `harness-e2e/required/bottom-navigation-text-scale.spec.ts` measures the result at
   * 100%, 150% and 200% text on five phone sizes.
   */
  it('keeps one row and sizes each item to its whole label', () => {
    const { container, unmount } = renderNav(390)
    const row = container.querySelector('nav > div:last-child')
    const rowClasses = (row?.getAttribute('class') ?? '').split(/\s+/)
    expect(rowClasses).toEqual(expect.arrayContaining(['flex', 'flex-nowrap']))
    expect(rowClasses).not.toContain('flex-wrap')
    expect(rowClasses).not.toContain('grid')
    const items = Array.from(row?.children ?? [])
    expect(items.length, 'four primary items and More').toBe(5)
    for (const item of items) {
      const classes = (item.getAttribute('class') ?? '').split(/\s+/)
      expect(classes, item.outerHTML.slice(0, 120)).not.toContain('flex-1')
      // A common 44 px basis that never shrinks (the width floor), never narrower than
      // the label, and the 44 px height floor.
      expect(classes, item.outerHTML.slice(0, 120)).toEqual(
        expect.arrayContaining(['flex-[1_0_44px]', 'min-w-min', 'min-h-[44px]']),
      )
      const label = item.querySelector('span[aria-hidden="true"]:not([data-text-role])')
      expect(label?.getAttribute('class')).toContain('whitespace-nowrap')
      expect(label?.getAttribute('class')).not.toMatch(/\btruncate\b/)
    }
    unmount()
  })

  /**
   * A wrapped bar is taller than the 64 px `--mobile-bottom-nav-height` token, so the
   * bar publishes its measured height and `index.css` reserves whichever is larger at
   * the end of every page (`--bottom-nav-safe-offset`, read by `PageShell`). jsdom has
   * no layout, so the two rectangles and the ResizeObserver are stubbed here.
   */
  it('publishes its measured height for the page padding, follows resizes and withdraws it', () => {
    const property = '--bottom-nav-measured-height'
    const callbacks: Array<() => void> = []
    let disconnected = 0
    const OriginalResizeObserver = globalThis.ResizeObserver
    class RecordingResizeObserver {
      constructor(callback: () => void) {
        callbacks.push(callback)
      }
      observe() {}
      unobserve() {}
      disconnect() {
        disconnected += 1
      }
    }
    globalThis.ResizeObserver = RecordingResizeObserver as unknown as typeof ResizeObserver
    let rowBottom = 728
    const rect = (top: number, bottom: number) =>
      ({ top, bottom, left: 0, right: 390, width: 390, height: bottom - top, x: 0, y: top, toJSON: () => ({}) }) as DOMRect
    const spy = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (
      this: HTMLElement,
    ) {
      if (this.tagName === 'NAV') return rect(600, 736)
      if (this.parentElement?.tagName === 'NAV') return rect(601, rowBottom)
      return rect(0, 0)
    })
    try {
      const { unmount } = renderNav(390)
      const root = document.documentElement
      // From the nav's top border to the end of the rows: 728 - 600.
      expect(root.style.getPropertyValue(property)).toBe('128px')
      expect(callbacks.length, 'the bar watches its rows').toBe(1)
      const [onResize] = callbacks
      rowBottom = 836
      act(() => onResize?.())
      expect(root.style.getPropertyValue(property)).toBe('236px')
      unmount()
      expect(disconnected).toBe(1)
      expect(root.style.getPropertyValue(property), 'withdrawn on unmount').toBe('')
    } finally {
      spy.mockRestore()
      globalThis.ResizeObserver = OriginalResizeObserver
    }

    const css = readFileSync(resolve(process.cwd(), 'src/index.css'), 'utf-8')
    expect(css).toMatch(
      /--bottom-nav-safe-offset:\s*calc\(max\(var\(--mobile-bottom-nav-height\),\s*var\(--bottom-nav-measured-height,\s*0px\)\)/,
    )
  })

  it('publishes nothing while the bar has no height (hidden at md and up)', () => {
    const { unmount } = renderNav(390)
    // jsdom's rectangles are all zero, which is what a `display: none` bar measures.
    expect(document.documentElement.style.getPropertyValue('--bottom-nav-measured-height')).toBe('')
    unmount()
  })
  it('matches snapshot at 360px with text labels visible', () => {
    const { container, unmount } = renderNav(360)
    expect(container.innerHTML).toMatchSnapshot()
    expect(container.textContent).toContain('Dashboard')
    expect(container.textContent).toContain('Apply')
    unmount()
  })

  it('matches snapshot at 390px and highlights More for nested profile routes', () => {
    const { container, unmount } = renderNav(390, '/student/profile/edit')
    expect(container.innerHTML).toMatchSnapshot()
    const moreButton = container.querySelector('button[aria-label="More navigation items"]')
    /*
      Task 13.6 remediation L6 (GATE-13.3-12): the active wash is `bg-accent`, not
      `bg-primary/10`.

      `text-primary` on a 10 % wash of itself measures **4.49 : 1** — marginally under
      AA's 4.5 — and axe reported it as a serious `color-contrast` row on this bar's
      active label and on the *More* label. `accent` / `accent-foreground` is an
      existing token pair in `src/styles/design-tokens.css` for a tinted surface with
      an accessible foreground, and it measures **7.2 : 1**.

      The claim this case makes is unchanged: **the More control is visibly
      highlighted for a nested profile route.** Only the token changed, so the
      assertion names the token the platform now uses — and asserts the retired one is
      gone, so a revert cannot pass silently.
    */
    expect(moreButton?.getAttribute('class')).toContain('bg-accent')
    expect(moreButton?.getAttribute('class')).toContain('text-accent-foreground')
    expect(moreButton?.getAttribute('class')).not.toContain('bg-primary/10')
    unmount()
  })

  it('opens More menu with overflow items', () => {
    const { container, unmount } = renderNav(390)
    const moreButton = container.querySelector('button[aria-label="More navigation items"]') as HTMLButtonElement | null
    expect(moreButton).not.toBeNull()

    act(() => {
      moreButton?.click()
    })

    const menu = container.querySelector('#bottom-navigation-overflow')
    expect(menu).not.toBeNull()
    expect(menu?.textContent).toContain('Notifications')
    expect(menu?.textContent).toContain('Profile & Settings')
    expect(menu?.textContent).toContain('Logout')
    unmount()
  })
})

/**
 * fixall F2.2, findings W2-R2-1 and W2-R2-2 (decided 2026-11-30 under the owner's
 * full approval): priority-plus. The bar keeps one row, shows the leading items that
 * fit and moves the rest into More; the More menu keeps to the space above the bar
 * and scrolls inside itself.
 */
describe('BottomNavigation priority-plus (fixall F2.2)', () => {
  beforeEach(() => {
    document.body.innerHTML = ''
  })

  describe('fitBottomNavItems', () => {
    const widths = [107, 71, 65, 56]

    it('shows every item when they all fit without More', () => {
      // 107 + 71 + 65 + 56 + 3 gaps of 4 = 311
      expect(fitBottomNavItems({ widths, moreWidth: 44, available: 311, gap: 4, limit: 4 })).toBe(4)
    })

    it('moves the last items into More when the row is too narrow', () => {
      // 311 does not fit in 304; 107 + 71 + 65 + More 44 + 3 gaps = 299 does.
      expect(fitBottomNavItems({ widths, moreWidth: 44, available: 304, gap: 4, limit: 4 })).toBe(3)
      // Only the first item beside More: 107 + 4 + 78 = 189 <= 200 < 107 + 71 + 78 + 8.
      expect(fitBottomNavItems({ widths, moreWidth: 78, available: 200, gap: 4, limit: 4 })).toBe(1)
    })

    it('shows only More when not even one item fits beside it', () => {
      expect(fitBottomNavItems({ widths: [214, 134], moreWidth: 78, available: 280, gap: 8, limit: 4 })).toBe(0)
    })

    it('never shows more than the count rule allows, even with room to spare', () => {
      const seven = [60, 60, 60, 60, 60, 60, 60]
      expect(fitBottomNavItems({ widths: seven, moreWidth: 44, available: 2000, gap: 4, limit: 4 })).toBe(4)
    })

    it('keeps the count rule while the row has not been laid out', () => {
      expect(fitBottomNavItems({ widths, moreWidth: 44, available: 0, gap: 4, limit: 4 })).toBe(4)
      expect(fitBottomNavItems({ widths: [60, 60, 60, 60, 60, 60], moreWidth: 44, available: 0, gap: 4, limit: 4 })).toBe(4)
    })
  })

  const studentItems: BottomNavItem[] = [
    { href: '/student/dashboard', label: 'My application', icon: LayoutDashboard },
    { href: '/student/communications', label: 'Messages', icon: Bell },
    { href: '/student/settings', label: 'Account', icon: Settings },
    { href: '/auth/signin', label: 'Logout', icon: LogOut, onClick: () => undefined, activeMatchPaths: [] },
  ]

  function renderLaidOut({
    rowWidth,
    copyWidths,
    navTop = 700,
  }: {
    rowWidth: number
    copyWidths: Record<string, number>
    navTop?: number
  }) {
    const clientWidth = vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(function (
      this: HTMLElement,
    ) {
      return this.parentElement?.tagName === 'NAV' && this.getAttribute('aria-hidden') !== 'true' ? rowWidth : 0
    })
    const rect = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (
      this: HTMLElement,
    ) {
      const box = (top: number, width: number, height: number) =>
        ({ top, bottom: top + height, left: 0, right: width, width, height, x: 0, y: top, toJSON: () => ({}) }) as DOMRect
      if (this.tagName === 'NAV') return box(navTop, 390, 80)
      const label = this.getAttribute('data-label') ?? ''
      if (this.parentElement?.getAttribute('aria-hidden') === 'true' && label in copyWidths) {
        return box(0, copyWidths[label], 64)
      }
      return box(0, 0, 0)
    })
    const container = document.createElement('div')
    document.body.appendChild(container)
    const root = createRoot(container)
    act(() => {
      root.render(
        <MemoryRouter initialEntries={['/student/dashboard']}>
          <BottomNavigation items={studentItems} isAuthenticated overflowMode />
        </MemoryRouter>,
      )
    })
    return {
      container,
      unmount() {
        act(() => root.unmount())
        container.remove()
        clientWidth.mockRestore()
        rect.mockRestore()
      },
    }
  }

  const copyWidths = { 'My application': 107, Messages: 71, Account: 65, Logout: 56, More: 44 }

  it('renders an invisible, aria-hidden, textless copy of every item and of More to measure', () => {
    const { container, unmount } = renderLaidOut({ rowWidth: 390, copyWidths })
    const nav = container.querySelector('nav')!
    const measure = nav.firstElementChild as HTMLElement
    expect(measure.getAttribute('aria-hidden')).toBe('true')
    expect(measure.className).toContain('invisible')
    expect(Array.from(measure.children).map((copy) => copy.getAttribute('data-label'))).toEqual([
      'My application',
      'Messages',
      'Account',
      'Logout',
      'More',
    ])
    expect(measure.querySelectorAll('a, button, [tabindex]')).toHaveLength(0)
    // The labels are generated content, not text: no second "Messages" to match.
    expect(measure.textContent).toBe('')
    // The bar itself is still the nav's last child, one row of controls.
    expect(nav.lastElementChild?.getAttribute('class')).toContain('flex-nowrap')
    unmount()
  })

  it('shows all four student items when they fit, with no More', () => {
    const { container, unmount } = renderLaidOut({ rowWidth: 390, copyWidths })
    const row = container.querySelector('nav > div:last-child')!
    expect(Array.from(row.children).map((item) => item.getAttribute('aria-label'))).toEqual([
      'My application',
      'Messages',
      'Account',
      'Logout',
    ])
    unmount()
  })

  it('moves the items that do not fit into More, last first, and keeps every destination reachable', () => {
    // jsdom has no stylesheet, so the row's padding and gap read as 0: the four items
    // need 299 px and do not fit in 295, three beside More need 287 and do.
    const { container, unmount } = renderLaidOut({ rowWidth: 295, copyWidths })
    const row = container.querySelector('nav > div:last-child')!
    expect(Array.from(row.children).map((item) => item.getAttribute('aria-label'))).toEqual([
      'My application',
      'Messages',
      'Account',
      'More navigation items',
    ])
    const more = row.querySelector<HTMLButtonElement>('button[aria-label="More navigation items"]')!
    act(() => more.click())
    const menu = container.querySelector('#bottom-navigation-overflow')!
    expect(Array.from(menu.querySelectorAll('[role="menuitem"]')).map((item) => item.getAttribute('aria-label'))).toEqual([
      'Logout',
    ])
    unmount()
  })

  it('keeps the open menu inside the space above the bar, scrolling inside itself', () => {
    const { container, unmount } = renderLaidOut({ rowWidth: 200, copyWidths: { ...copyWidths, More: 78 }, navTop: 300 })
    const more = container.querySelector<HTMLButtonElement>('button[aria-label="More navigation items"]')!
    act(() => more.click())
    const menu = container.querySelector<HTMLElement>('#bottom-navigation-overflow')!
    // 300 px above the bar, less the 12 px gap and an 8 px top margin.
    expect(menu.style.maxHeight).toBe('280px')
    expect(menu.className).toContain('overflow-y-auto')
    expect(menu.className).toContain('bottom-full')
    // Its items wrap onto as many rows as their whole labels need.
    expect(menu.querySelector('div.flex-wrap')).not.toBeNull()
    unmount()
  })
})
