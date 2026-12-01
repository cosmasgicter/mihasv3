/**
 * fixall F2.9, the task 35.1 sign-off pack's third note: the desktop sidebar cut the
 * identity block's words to "Beanola Stud…" at 1440x900 (`truncate`), and the block's
 * accessible name ("Beanola Admissions") did not hold them.
 *
 * Now the words wrap and the name holds them in full, collapsed or not. jsdom lays
 * nothing out, so the wrap itself is measured in a real browser by
 * `student-wizard-mobile.spec.ts`; this file pins the classes and the name.
 */
import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

const authState: { user: Record<string, unknown> | null; isAdmin: boolean } = {
  user: { id: 'student-1', role: 'student' },
  isAdmin: false,
}
const sidebarState = { collapsed: false, setCollapsed: vi.fn() }

vi.mock('@/contexts/AuthContext', () => ({ useAuth: () => authState }))
vi.mock('@/contexts/SidebarContext', () => ({ useSidebar: () => sidebarState }))
vi.mock('@/contexts/CapabilityContext', () => ({
  useCapabilities: () => ({ isSuperAdmin: false, can: () => false, canForInstitution: () => false }),
}))
vi.mock('@/components/navigation/tenantNav', () => ({ useTenantNavItem: () => null }))

const { DesktopSidebar } = await import('@/components/navigation/DesktopSidebar')

function renderSidebar() {
  return render(
    <MemoryRouter initialEntries={['/student/dashboard']}>
      <DesktopSidebar />
    </MemoryRouter>,
  )
}

afterEach(() => {
  cleanup()
  authState.user = { id: 'student-1', role: 'student' }
  authState.isAdmin = false
  sidebarState.collapsed = false
})

describe('the desktop sidebar identity block (fixall F2.9)', () => {
  it('wraps its words instead of cutting them, and its name holds them in full', () => {
    renderSidebar()
    const label = screen.getByText('Beanola Student')
    expect(label.className).not.toMatch(/\btruncate\b/)
    expect(label.className).toMatch(/\bbreak-words\b/)
    expect(screen.getByRole('img', { name: 'Admissions, Beanola Student' })).toBeTruthy()
  })

  it('keeps the full name when the sidebar is collapsed and the words are hidden', () => {
    sidebarState.collapsed = true
    renderSidebar()
    expect(screen.queryByText('Beanola Student')).toBeNull()
    expect(screen.getByRole('img', { name: 'Admissions, Beanola Student' })).toBeTruthy()
  })

  it('names the admin workspace the same way', () => {
    authState.user = { id: 'admin-1', role: 'admin' }
    authState.isAdmin = true
    renderSidebar()
    expect(screen.getByRole('img', { name: 'Admissions, Beanola Admin' })).toBeTruthy()
    expect(screen.getByText('Beanola Admin').className).not.toMatch(/\btruncate\b/)
  })
})
