/**
 * A build with jobs-ops not enabled shows the "not enabled" page and calls no API
 * (fixall F1.7, decided 2026-11-30 under the owner's full approval).
 *
 * While decision D1 freezes jobs-ops, the jobs-ops origin is left out of the
 * backend's CORS allowlist (least privilege), so any call from that site would
 * fail and the router-root gate would show "Could not reach the backend". The
 * build-time setting `VITE_JOBS_OPS_ENABLED` (off unless set to `true`) makes the
 * app render the not-enabled page before any provider mounts: no session
 * bootstrap, no metadata read, no feature query.
 */
import { render, screen } from '@testing-library/react'
import { createElement } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('@/lib/env', () => ({
  env: { apiBaseUrl: 'http://localhost:8000', demoMode: false, jobsOpsEnabled: false },
}))

import App from '@/App'

describe('App built with jobs-ops not enabled (task F1.7)', () => {
  const fetchSpy = vi.fn(() => Promise.reject(new Error('no API call is allowed in this build')))

  beforeEach(() => {
    fetchSpy.mockClear()
    vi.stubGlobal('fetch', fetchSpy)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('renders the not-enabled page, names both settings, and calls nothing', async () => {
    render(createElement(App))
    expect(await screen.findByText('Jobs-ops is not enabled')).toBeInTheDocument()
    expect(screen.getByText(/VITE_JOBS_OPS_ENABLED=true/)).toBeInTheDocument()
    expect(screen.getByText(/ENABLE_JOBS_OPS_ROUTES=true/)).toBeInTheDocument()
    // Give any effect a chance to fire before asserting nothing was requested.
    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(fetchSpy).not.toHaveBeenCalled()
    expect(screen.queryByText(/Could not reach the backend/)).not.toBeInTheDocument()
  })
})
