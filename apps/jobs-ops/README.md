# Jobs Ops

This app is the production-grade v1 operator dashboard for the AI job hunting platform.

## What Exists

- Vite + React + TypeScript workspace app
- polished operator shell with responsive navigation and command palette
- data-driven route screens for jobs, applications, automation, outreach, email, documents, integrations, sources, reports, review, and audit
- searchable and filterable jobs inbox with loading states on major views
- typed API client contracts for the seeded backend
- shared UI helpers for progress bars and formatting

## Turning It On

Jobs-ops is frozen (decision D1) and off by default in two places:

- **The build.** The app shows "Jobs-ops is not enabled" and calls no API unless it is built with
  `VITE_JOBS_OPS_ENABLED=true` (`src/lib/env.ts`, fixall F1.7). For local work, run
  `VITE_JOBS_OPS_ENABLED=true bun run dev`; demo mode (`VITE_JOBS_OPS_DEMO_MODE=true`) needs it too.
  The production image takes it as a build argument (`apps/admissions/Dockerfile`), which the
  deploy workflow does not pass.
- **The backend.** Every jobs-ops route answers 404 unless `ENABLE_JOBS_OPS_ROUTES` is on. A
  build with the setting on still shows the not-enabled page while the backend reports it off.

A production build that turns it on also needs the jobs-ops origin in the backend's
`CORS_ALLOWED_ORIGINS`, which the environment template leaves out while jobs-ops is frozen.

## What Does Not Exist Yet

- authentication integration
- real backend persistence for the new jobs domains
- provider-backed document generation
- browser automation flows
- fully live analytics pipelines

## Suggested Next Build Order

1. Add authentication and protected routing.
2. Replace seeded backend responses with persistent Django models.
3. Add document diffing and automation evidence drawers.
4. Wire Telegram, Zoho, OpenAI, and storage providers.
5. Add live Celery-driven discovery and automation execution.

## App Structure

```text
src/
  app/
    layout/
    providers.tsx
    router.tsx
  components/ui/
  features/
    overview/
    jobs/
    job-applications/
    automation/
    outreach/
    email/
    documents/
    integrations/
    sources/
    analytics/
    review/
    audit/
  lib/
  services/api/
  stores/
```
