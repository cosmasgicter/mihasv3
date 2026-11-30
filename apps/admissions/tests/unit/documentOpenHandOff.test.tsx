/**
 * fixall F2.7 (finding W2-R1-7, decided 2026-11-30 under the owner's full approval):
 * the opener after the browser has the document.
 *
 * `/student/documents/open` signs a URL and hands it to the browser with
 * `location.replace`. A browser with no PDF viewer saves the file as a download and
 * keeps the page, which kept saying "Opening your document…" forever (seen in
 * Playwright's headless shell). Once the page is still here after the hand-off, it now
 * says the document was sent to the browser, where to look, and offers "Open it again",
 * which signs a fresh URL.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const getSignedUrl = vi.fn()
const listByApplication = vi.fn()
const getOfficialDocument = vi.fn()

vi.mock('@/services/documents', () => ({
  documentService: {
    getSignedUrl: (...args: unknown[]) => getSignedUrl(...args),
    listByApplication: (...args: unknown[]) => listByApplication(...args),
  },
}))
vi.mock('@/services/officialDocuments', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/services/officialDocuments')>()
  return {
    ...actual,
    officialDocumentService: {
      ...actual.officialDocumentService,
      getOfficialDocument: (...args: unknown[]) => getOfficialDocument(...args),
    },
  }
})

const { default: DocumentOpen } = await import('@/pages/student/DocumentOpen')

const DOC_ID = 'dddddddd-dddd-4ddd-8ddd-dddddddddddd'
const SIGNED = 'https://signed.test/documents/slip.pdf?X-Amz-Signature=first'
const SIGNED_AGAIN = 'https://signed.test/documents/slip.pdf?X-Amz-Signature=second'
const replace = vi.fn()
const HAND_OFF_WAIT = { timeout: 6_000 }

function renderOpener(search: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[`/student/documents/open${search}`]}>
        <DocumentOpen />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  for (const mock of [getSignedUrl, listByApplication, getOfficialDocument, replace]) mock.mockReset()
  vi.stubGlobal('location', { ...window.location, replace })
})
afterEach(() => {
  vi.unstubAllGlobals()
})

describe('the opener once the browser has the document (fixall F2.7)', () => {
  it('replaces "Opening your document…" with what happened and a way to open it again', async () => {
    getSignedUrl.mockResolvedValue({ url: SIGNED })
    renderOpener(`?doc=${DOC_ID}`)

    await waitFor(() => expect(replace).toHaveBeenCalledWith(SIGNED))
    const status = screen.getByRole('status')
    expect(status.textContent).toMatch(/Opening your document/)

    await screen.findByRole('button', { name: /^open it again$/i }, HAND_OFF_WAIT)
    // The same live element, so the change is announced.
    expect(screen.getByRole('status')).toBe(status)
    expect(status.textContent).toBe('Your document was sent to your browser.')
    expect(screen.getByText("If it didn't open in this tab, look for it in your downloads.")).toBeTruthy()
    expect(screen.queryByText(/Opening your document/)).toBeNull()
    expect(screen.getByRole('link', { name: /back to application status/i })).toBeTruthy()
  }, 15_000)

  it('opens it again with a freshly signed URL, and the pressed button keeps focus', async () => {
    getSignedUrl.mockResolvedValueOnce({ url: SIGNED }).mockResolvedValueOnce({ url: SIGNED_AGAIN })
    renderOpener(`?doc=${DOC_ID}`)

    const again = await screen.findByRole('button', { name: /^open it again$/i }, HAND_OFF_WAIT)
    again.focus()
    fireEvent.click(again)

    await waitFor(() => expect(replace).toHaveBeenLastCalledWith(SIGNED_AGAIN))
    expect(getSignedUrl).toHaveBeenCalledTimes(2)
    expect(again.textContent).toMatch(/Opening your document/)
    expect(again.getAttribute('aria-disabled')).toBe('true')
    expect(document.activeElement).toBe(again)

    await waitFor(() => expect(again.textContent).toMatch(/^open it again$/i), HAND_OFF_WAIT)
    expect(again.getAttribute('aria-disabled')).toBeNull()
    expect(document.activeElement).toBe(again)
  }, 20_000)

  it('claims no hand-off for a link it could not sign', async () => {
    getSignedUrl.mockRejectedValue(Object.assign(new Error('HTTP 500'), { status: 500 }))
    renderOpener(`?doc=${DOC_ID}`)

    expect(await screen.findByText(/can.t be opened right now/i)).toBeTruthy()
    await new Promise((resolve) => setTimeout(resolve, 3_000))
    expect(screen.queryByText(/sent to your browser/i)).toBeNull()
    expect(replace).not.toHaveBeenCalled()
  }, 15_000)
})
