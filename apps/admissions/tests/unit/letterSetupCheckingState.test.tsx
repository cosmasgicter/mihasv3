/**
 * fixall F2.6 (decided 2026-11-30 under the owner's full approval): a letter's controls
 * before its setup read answers.
 *
 * SJR R7-d learns from a read whether the school has set a profile-required letter up.
 * Until that read answered, the surface offered "Prepare acceptance letter" and "Email
 * acceptance letter to me", which can only fail when the school has not; a failed read
 * was swallowed and left them offered. Now:
 *
 * - until the read answers, the letter shows one disabled "Checking letter setup…"
 *   control and no Prepare or Email, and the status sentence does not claim it can be
 *   prepared;
 * - a failed read shows a truthful retry of the read;
 * - focus is never lost: "Try again", the check and Prepare are one element, and when
 *   the read finds the letter not set up the focus moves to the note that replaces the
 *   control.
 */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const APP_ID = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
const calls: string[] = []

interface Deferred {
  promise: Promise<unknown>
  resolve: (value: unknown) => void
  reject: (reason: unknown) => void
}
function deferred(): Deferred {
  let resolve!: (value: unknown) => void
  let reject!: (reason: unknown) => void
  const promise = new Promise<unknown>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

let listAnswer: () => Promise<unknown> = async () => []
const letterReads: Deferred[] = []

vi.mock('@/services/client', () => ({
  apiClient: {
    request: vi.fn(async (endpoint: string) => {
      calls.push(endpoint)
      if (endpoint.endsWith('/official-documents/')) return listAnswer()
      if (endpoint.includes('/official-documents/acceptance_letter/')) {
        const read = deferred()
        letterReads.push(read)
        return read.promise
      }
      return null
    }),
  },
}))
vi.mock('@/lib/apiErrorLogger', () => ({ logApiError: vi.fn() }))
vi.mock('@/hooks/usePortalBrand', () => ({
  usePortalBrand: () => ({ brandName: 'Example College', isWhiteLabel: true, supportEmail: 'admissions@example.test' }),
}))

const { DocumentButtons } = await import('@/components/student/DocumentButtons')

const NOT_REQUESTED = {
  document_id: null,
  document_type: 'acceptance_letter',
  status: 'not_requested',
  historical: false,
  job: { state: 'none', can_retry: false },
}
const SETUP = {
  ...NOT_REQUESTED,
  status: 'setup_required',
  error_code: 'DOCUMENT_PROFILE_NOT_CONFIGURED',
}

function renderLetter() {
  render(
    <MemoryRouter>
      <DocumentButtons applicationId={APP_ID} status="approved" paymentStatus="verified" />
    </MemoryRouter>,
  )
}

async function letterReadStarted(count = 1): Promise<Deferred> {
  await waitFor(() => expect(letterReads.length).toBeGreaterThanOrEqual(count))
  return letterReads[count - 1]
}

function claimedSheetCount(): number {
  const label = screen.getByTestId('document-options-trigger').textContent ?? ''
  return Number(/\((\d+)\)/.exec(label)?.[1])
}

describe('a letter before its setup read answers (fixall F2.6)', () => {
  beforeEach(() => {
    calls.length = 0
    letterReads.length = 0
    listAnswer = async () => []
  })

  it('shows one disabled "Checking letter setup…" control and no Prepare or Email until the read answers', async () => {
    renderLetter()
    const read = await letterReadStarted()

    const checking = screen.getByRole('button', { name: /checking letter setup/i })
    expect(checking.getAttribute('aria-disabled')).toBe('true')
    expect(screen.queryByRole('button', { name: /prepare acceptance letter/i, hidden: true })).toBeNull()
    expect(screen.queryByRole('button', { name: /email acceptance letter/i, hidden: true })).toBeNull()
    expect(screen.getByTestId('document-status-summary').textContent).toBe(
      'Checking whether your acceptance letter can be prepared.',
    )
    // The sheet's count is still exactly what it holds.
    const sheet = screen.getByTestId('document-options-panel')
    expect(sheet.querySelectorAll('button')).toHaveLength(claimedSheetCount())
    // Pressing it does nothing: no request, no state change.
    const before = calls.length
    fireEvent.click(checking)
    expect(calls.length).toBe(before)

    await act(async () => read.resolve(NOT_REQUESTED))
    expect(await screen.findByRole('button', { name: /prepare acceptance letter/i })).toBeTruthy()
    expect(screen.getByRole('button', { name: /email acceptance letter/i, hidden: true })).toBeTruthy()
    expect(screen.queryByRole('button', { name: /checking letter setup/i })).toBeNull()
    expect(screen.getByTestId('document-status-summary').textContent).toMatch(/can be prepared now/i)
  })

  it('holds that state from the first render, while the issued list is still loading', () => {
    listAnswer = () => new Promise(() => {})
    renderLetter()
    expect(screen.getByRole('button', { name: /checking letter setup/i }).getAttribute('aria-disabled')).toBe('true')
    expect(screen.queryByRole('button', { name: /prepare acceptance letter/i, hidden: true })).toBeNull()
    expect(screen.getByTestId('document-status-summary').textContent).not.toMatch(/can be prepared now/i)
  })

  it('shows a truthful retry when the read fails, and keeps focus on the one control through it', async () => {
    renderLetter()
    const first = await letterReadStarted(1)
    await act(async () => first.reject(Object.assign(new Error('Network error'), { status: 0 })))

    const retry = await screen.findByRole('button', { name: /^try again$/i })
    expect(retry.getAttribute('aria-disabled')).toBeNull()
    expect(screen.getByTestId('document-status-summary').textContent).toBe(
      "We couldn't check whether your acceptance letter can be prepared. Check your connection, then try again.",
    )
    expect(screen.getByTestId('document-live-status').textContent).toBe("We couldn't check your acceptance letter.")
    expect(screen.queryByRole('button', { name: /prepare acceptance letter/i, hidden: true })).toBeNull()

    retry.focus()
    fireEvent.click(retry)
    const second = await letterReadStarted(2)
    // The same element, now checking, and it kept focus.
    expect(retry.textContent).toMatch(/checking letter setup/i)
    expect(retry.getAttribute('aria-disabled')).toBe('true')
    expect(document.activeElement).toBe(retry)

    await act(async () => second.resolve(NOT_REQUESTED))
    await waitFor(() => expect(retry.textContent).toMatch(/prepare acceptance letter/i))
    expect(document.activeElement).toBe(retry)
  })

  it('moves focus to the note when the read finds the letter not set up while the control has focus', async () => {
    renderLetter()
    const read = await letterReadStarted()
    const checking = screen.getByRole('button', { name: /checking letter setup/i })
    checking.focus()
    expect(document.activeElement).toBe(checking)

    await act(async () => read.resolve(SETUP))
    const note = await screen.findByText(/Example College is still setting it up/i)
    const holder = screen.getByTestId('official-document-acceptance_letter')
    expect(within(holder).queryByRole('button', { name: /checking letter setup|prepare/i })).toBeNull()
    expect(document.activeElement).not.toBe(document.body)
    expect((document.activeElement as HTMLElement).contains(note)).toBe(true)
  })
})
