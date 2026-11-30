import { RouterProvider } from 'react-router-dom'

import { JobsOpsNotEnabled } from '@/app/JobsOpsNotEnabled'
import { AppProviders } from '@/app/providers'
import { router } from '@/app/router'
import { env } from '@/lib/env'

export default function App() {
  // A build with jobs-ops not enabled renders the not-enabled page before any provider
  // mounts, so it makes no session, metadata or feature request (fixall F1.7).
  if (!env.jobsOpsEnabled) return <JobsOpsNotEnabled notBuilt />
  return (
    <AppProviders>
      <RouterProvider router={router} />
    </AppProviders>
  )
}
