import { EmptyState } from '@/components/ui/EmptyState'

/**
 * Shown instead of the whole dashboard when jobs-ops is disabled (platform-simplification
 * task 12.2, requirement 3.6). It names the setting an operator changes. No feature route
 * is mounted behind it.
 *
 * `notBuilt`: this build has jobs-ops off (`VITE_JOBS_OPS_ENABLED` unset, fixall F1.7), so
 * the page appears before anything asks the backend, and turning jobs-ops on also needs a
 * build with the setting on.
 */
export function JobsOpsNotEnabled({ notBuilt = false }: { notBuilt?: boolean }) {
  const message = notBuilt
    ? 'An operator turns it on by building this app with VITE_JOBS_OPS_ENABLED=true and setting ENABLE_JOBS_OPS_ROUTES=true on the backend.'
    : 'An operator turns it on by setting ENABLE_JOBS_OPS_ROUTES=true on the backend.'
  return (
    <main className="mx-auto flex min-h-screen max-w-2xl items-center px-4 py-10">
      <div className="w-full">
        <EmptyState title="Jobs-ops is not enabled" message={message} />
      </div>
    </main>
  )
}
