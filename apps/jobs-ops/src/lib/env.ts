export const env = {
  apiBaseUrl: import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000',
  demoMode: import.meta.env.VITE_JOBS_OPS_DEMO_MODE === 'true',
  // Build-time switch (fixall F1.7). Off unless the build sets VITE_JOBS_OPS_ENABLED=true:
  // while decision D1 freezes jobs-ops the app shows its "not enabled" page and calls no API.
  jobsOpsEnabled: import.meta.env.VITE_JOBS_OPS_ENABLED === 'true',
}
