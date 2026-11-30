/**
 * The `/apply` alias is a student route in the shell (fixall F2.5).
 *
 * `/apply` renders the application wizard, as `/student/application-wizard` does,
 * but `AppLayout`'s `isStudentRoute` tested only the `/student` prefix. So on
 * `/apply` a student's mobile header lost its profile, notification and log-out
 * controls: measured at 390x844 in the canonical browser (finish-2026-11-21 report),
 * profile 1 -> 0, log out 1 -> 0. Old commit `34fdea8be` on
 * `fix/mobile-usability-code-audit` counted `/apply` as a student route; this is
 * that one line, redone on today's `AppLayout.tsx`.
 *
 * jsdom has no layout, so this renders the shell with its providers stubbed and
 * asserts only what the DOM can answer: which controls the mobile header carries.
 */
import { cleanup, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

const authState = { user: { id: 'student-1', role: 'student' } as Record<string, unknown> | null, isAdmin: false }

vi.mock('@/contexts/AuthContext', () => ({
  useAuth: () => authState,
}))
vi.mock('@/hooks/useSignOutAction', () => ({
  useSignOutAction: () => ({ signOut: vi.fn(async () => undefined), isSigningOut: false }),
}))
vi.mock('@/hooks/useResponsive', () => ({
  useResponsive: () => ({ isMobile: true, isTablet: false, isDesktop: false, width: 390 }),
}))
vi.mock('@/hooks/useScrollRestoration', () => ({ useScrollRestoration: () => undefined }))
vi.mock('@/contexts/CapabilityContext', () => ({
  useCapabilities: () => ({ isSuperAdmin: false, can: () => false, canForInstitution: () => false }),
}))
vi.mock('@/components/navigation/tenantNav', () => ({ useTenantNavItem: () => null }))
vi.mock('@/components/navigation/DesktopSidebar', () => ({ DesktopSidebar: () => null }))
vi.mock('@/components/navigation/Header', () => ({
  Header: () => null,
  PLATFORM_SCOPE_LABEL: 'Platform admin · all schools',
}))
vi.mock('@/components/student/NotificationBell', () => ({
  NotificationBell: () => (
    <button type="button" aria-label="Open notifications">
      bell
    </button>
  ),
}))
vi.mock('@/components/smoothui/page-transition', () => ({
  RouteTransition: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}))

import { AppLayout } from '@/components/navigation/AppLayout'

function renderShellAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AppLayout>
        <p>page</p>
      </AppLayout>
    </MemoryRouter>,
  )
}

function mobileHeader(): HTMLElement {
  const header = document.querySelector<HTMLElement>('header.fixed')
  if (!header) throw new Error('the mobile page header is not rendered')
  return header
}

afterEach(() => cleanup())

describe('the mobile header on student routes (fixall F2.5)', () => {
  it.each(['/apply', '/student/application-wizard', '/student/dashboard'])(
    'gives a student the profile, notification and log-out controls on %s',
    (path) => {
      renderShellAt(path)
      const header = within(mobileHeader())
      expect(header.getByRole('button', { name: 'Open profile settings' })).toBeTruthy()
      expect(header.getByRole('button', { name: 'Open notifications' })).toBeTruthy()
      expect(header.getByRole('button', { name: 'Log out' })).toBeTruthy()
    },
  )

  it('keeps the wizard alias out of the bottom navigation, as the wizard route', () => {
    renderShellAt('/apply')
    expect(screen.queryByRole('navigation', { name: 'Bottom navigation' })).toBeNull()
  })
})
