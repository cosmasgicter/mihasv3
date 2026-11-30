---
inclusion: always
---

# Beanola Platform Product Context

**Beanola Technologies owns and operates the Platform.** MIHAS, KATC, and any
future university or college are **tenants** of the Beanola-owned admissions
platform — they are example tenants, never the platform identity or platform
owner. Treat any code, copy, or assumption that casts MIHAS/KATC as "the
platform" as authority drift to be corrected, not preserved.

The Platform is a multi-application monorepo with two active product surfaces:

- `apps/admissions/` for student admissions and admissions operations (a
  Beanola-owned, multi-tenant admissions product serving MIHAS, KATC, and future
  schools)
- `apps/jobs-ops/` for the AI job hunting and outreach operations platform

Both are backed by the Django API in `backend/`. Treat changes as production-sensitive: the repo handles real applicant data, operational workflows, credentials, messaging, and automation plans.

> **Enterprise multi-tenancy is a hard architectural rule.** Beanola owns the
> Platform; tenants are scoped `Institution` records. Backend permissions are the
> only security boundary — frontend hiding is never the boundary. For the full
> role/capability model, tenant-isolation invariants, domain lifecycle, offering
> model, application routing, navigation rules, audit requirements, data-leakage
> prevention, and the no-legacy-hardcoding rule, see
> `.kiro/steering/enterprise-tenancy.md`.

## Current Platform State

- `apps/admissions/` remains the live student and admin admissions experience.
- `apps/jobs-ops/` is a frontend over scaffold APIs: its backend routes are off by default behind `ENABLE_JOBS_OPS_ROUTES` and serve seed data when on. Decision D1 is confirmed as a freeze (2026-11-08) and implemented (tasks 12.1 and 12.2): with the flag off every jobs-ops route answers 404 and the jobs-ops UI says it is not enabled. Platform attribution stays in the metadata response either way.
- `backend/` is the canonical server implementation for both product areas.
- `shared/` exists for intentionally shared code, but remains lightly used.

### Error Monitoring

The platform uses GlitchTip (Sentry-compatible, free tier) for error tracking. Both frontend and backend report to a single GlitchTip project (22431). Backend errors are captured automatically by `sentry-sdk` with Django and Celery integrations. Frontend errors are captured by `@sentry/react`. CSP violations are reported via the `report-uri` directive in the Vercel CSP header. Both SDKs are configured via DSN environment variables (`GLITCHTIP_DSN` for backend, `VITE_GLITCHTIP_DSN` for frontend). The legacy `ErrorLog` model and `error_logs` table are preserved but no longer written to. The `POST /api/v1/errors/report/` endpoint still accepts reports for backwards compatibility, forwarding them to GlitchTip. `ERROR_ALERT_EMAIL` remains in use for non-error-monitoring alerts (uptime, payment failures, SLA breaches).

## Hard Constraints

| Rule | Reason |
|------|--------|
| Never remove admissions auto-save behavior without a replacement | Students often apply on unstable connections and must not lose progress |
| Never fabricate candidate qualifications, documents, or outreach claims | Jobs-ops automation must remain truthful and reviewable |
| Never block core flows on third-party verification APIs | External checks and provider integrations must degrade gracefully |
| Never log PII, secrets, resume contents, or document bodies | The repo handles sensitive personal and operational data |
| Preserve backward data compatibility | Existing Neon schema and production records must stay usable |
| Preserve mobile-first usability for admissions and review workflows | Many users operate on phones and weak networks |
| Keep auth cookie and CSRF protections intact | Admissions and operator actions are state-changing and sensitive |
| Treat uploads, automation evidence, and outbound messaging as high risk | These flows have legal, operational, and reputational impact |

## Product Areas

### Admissions

- Student onboarding, profile management, application wizard, document upload, payment via Lenco gateway, interview progression, and decisions
- Admin and reviewer tools for application review, verification, fee management, payment status override, audit, and operational oversight. Reviewers get a **deterministic** review-readiness checklist computed by the same evaluator submission re-runs — payment gate, required documents, identity verification, grade/eligibility results, duplicate/late flags, and allowed next actions. There is no generative review summary: admissions-v2 task 7.4 removed `GET /api/v1/applications/{id}/admin-summary/` under R11.1.
- Payment is processed in real-time via the Lenco inline widget — no manual proof-of-payment uploads
- **No generative AI touches admissions data or decisions** (R11.1). Server-side Tesseract OCR may *propose* grade candidates from an uploaded result slip with confidence and provenance; the student confirms each row before it becomes application data, a manual entry always wins, and an unrecognised subject label stays unresolved rather than being guessed. The wizard's review-step summary is composed deterministically from stored fields and current validation results. The only generative integration on the platform is jobs-ops' (`backend/apps/jobs/ai_service.py`).

#### Current Admissions Flow Contract

- Student submission is finalized through the dedicated backend endpoint `POST /api/v1/applications/{id}/submit/`, not by generic application updates.
- Payment ownership is split at submission (R12.3, finding STU-09). The **wizard**
  owns pre-submission pay-or-defer. **`/student/payment`** owns every
  post-submission state — deferred, failed, expired, and pending recovery
  (`action_required` / `provider_processing`) — plus payment history, and it may
  take a payment for a fee still owed after submission. It is not a read-only
  surface, and it never shows a draft: a student with only a draft is handed back
  to the wizard. The wizard renders no history and no recovery.
- Every student View or Open control for a document is a plain anchor to the in-app opener `/student/documents/open`, which signs at the moment it is opened (SJR task 3.17, R5-a). The status workspace lists every current document from the documents endpoint, the wizard panel shows View for an uploaded requirement, and an official document is "Prepare" until the platform has issued it, then "Open". A student keeps reading an issued slip after the application status changes.
- Student interview lists should be loaded through the single-query endpoint `GET /api/v1/applications/interviews/?mine=true` rather than one request per application.
- Student-facing payment reads must normalize legacy `verified` and newer `paid` / `successful` states consistently.
- `deferred` is a distinct canonical payment status. Students who deferred payment see a reminder to complete payment. Submission is allowed with deferred payment status.
- Profile and settings forms must protect unsaved edits before navigation and provide accessible inline save feedback in addition to toast notifications. The Settings `onSubmit` handler uses explicit field-by-field merge with null-safe fallbacks in `reset()` to prevent isDirty persistence after save.
- Current fact, finding C-15 (open, no spec owns the fix): the Settings page does not meet the bullet above today. The "Sex" field never shows the saved value, and "Unsaved changes" never clears after a save.
- Application tracking (`GET /api/v1/applications/track/`) validates code format (`APP-YYYYMMDD-XXXXXXXX` or `TRK-XXXXXXXXXXXX`) and returns actionable error messages — 400 with format guidance for invalid formats, descriptive 404 for valid-format codes not found.
- Sessions list (`GET /api/v1/sessions/`) uses the standard `{"success": true, "data": [...]}` envelope and validates user_id before querying.
- Token refresh (`POST /api/v1/auth/refresh/`) returns `NO_REFRESH_TOKEN` error code when the cookie is missing, distinct from `TOKEN_EXPIRED` for expired/blacklisted tokens.
- Students can withdraw applications from `submitted`, `under_review`, or `waitlisted` statuses via `POST /api/v1/applications/{id}/withdraw/` with a reason (10–500 chars). Withdrawal is terminal and frees the intake spot.
- Waitlisted students see their position and are auto-promoted when spots open (withdrawal, rejection, enrollment expiry).
- Conditionally approved applications have attached conditions with deadlines. All conditions must be met/waived before enrollment. Expired conditions trigger auto-rejection.
- Late applications are accepted within a configurable grace period after the intake deadline, flagged with `is_late_submission=True`, and may require a late fee.
- Approved students must confirm enrollment by a deadline (from academic calendar or default 14 days). Unconfirmed enrollments expire and trigger waitlist promotion.
- Students can request amendments to personal fields (phone, email, address, next of kin) on submitted applications, subject to admin approval (max 3 pending).
- Payment attempts are limited to 5 per application. A payment still pending after 24 hours is checked with the provider first (fixall F1.3, decided 2026-11-30): it settles as the provider says, stays pending while the provider cannot answer or calls it pending, and expires only when the provider has no collection under its reference or it never had one.
- Communication templates in the `communication_templates` table drive all notification and email content with `{{variable}}` substitution.

### Jobs Ops

- Job discovery, scoring, review, and application orchestration
- Resume/document tailoring and application package generation
- Outreach CRM, email operations, analytics, reporting, and integration controls
- Human-in-the-loop automation for risky or ambiguous actions
- Platform attribution must remain visible in backend metadata: creator `Cosmas Kanchepa`, developed by `Beanola Technologies`, backlink `https://beanola.com`

## API Contract

The frontend apps consume the Django `/api/v1/` contract directly. There is no translation layer or compatibility shim.

- Admissions uses resource-style REST paths under `/api/v1/`.
- Jobs-ops also uses resource-style REST paths under `/api/v1/`.
- Jobs-ops must use domain-specific routes such as `/api/v1/jobs/`, `/api/v1/job-applications/`, `/api/v1/outreach/...`, `/api/v1/automation/...`, `/api/v1/email/...`, `/api/v1/analytics/...`, and `/api/v1/meta/platform/`.
- Do not reintroduce stale repo conventions such as root-level `src/`, `api-src/`, `api/`, or `django_api/`.
- Do not introduce `?action=` query-parameter patterns.

## Primary Users

| Role | Capabilities |
|------|-------------|
| Student | Apply, upload documents, track status, pay, manage their own profile |
| Admin (Tenant_Admin) | Scoped school operator. Reviews admissions applications, manages settings, verifies documents and payments **only for the Institution(s) they are explicitly assigned** via active memberships/grants. Generic `admin` alone is never platform-wide authority. |
| Reviewer | Scoped read/review of assigned admissions data for assigned Institutions only |
| Super Admin (Beanola) | Beanola platform operator with platform-wide authority across all tenants and system administration |

Authority is resolved through capabilities (`platform.*` / `tenant.*`) by the
backend `AdminCapabilityService`, never by comparing raw role strings. See
`.kiro/steering/enterprise-tenancy.md` for the full model.
| Jobs Operator | Review jobs, approve actions, manage sources, documents, outreach, analytics, and automation |
| Candidate Owner | Uses jobs-ops outputs, receives alerts, approves risky actions, reviews outreach/application materials |

## Core Application Flows

### Admissions

`Registration -> Profile Setup -> Application Wizard -> Payment (mobile money / card / defer) -> Submission -> Interview -> Decision`

Email verification is not implemented and is not part of the flow (decision D8, confirmed 2026-11-08, option B). The reasoning and the retained `email_verified` column are recorded in the module note of `backend/apps/common/email_links.py`.

Admissions expectations:

- Multi-step application flow remains the core student journey.
- Auto-save must remain silent and resilient. It covers the answers and the grade grid (grades are saved by the draft machine within the debounce, as a partial set; "Saved" is shown only when nothing is pending).
- Eligibility checks are advisory, not hard blockers.
- Drafts must survive refreshes, reconnects, and interrupted sessions.
- Payment is handled by the Lenco inline widget in the payment step — no manual proof-of-payment.
- Mobile money is the primary payment method; card widget is secondary. Students may defer payment and submit without paying upfront.
- NRC or Passport document upload is mandatory before submission.

### Jobs Ops

`Discovery -> Normalization -> Match Scoring -> Review/Approval -> Document Tailoring -> Application/Outreach -> Tracking -> Reporting`

Jobs-ops expectations:

- Every automation attempt must leave evidence and logs.
- High-risk actions must remain approval-gated.
- Suggested AI outputs must be explainable and editable.
- Email, Telegram, provider credentials, and automation state must be treated as operationally sensitive.

## Business Rules

| Rule | Details |
|------|---------|
| Payment timing | Application fee is collected via Lenco gateway before submission. Admin can override payment status for offline payments. Students may also defer payment and submit without paying upfront. |
| Payment state compatibility | Treat legacy `verified` and current paid/successful payment outcomes as equivalent verified states in student-facing reads and review tools. `deferred` is a distinct canonical status — students who deferred see a reminder to pay. |
| Payment retry limits | Maximum 5 payment attempts per application. A payment pending for more than 24 hours expires only when the provider confirms it did not complete (no collection under its reference, or no reference at all); nothing expires a payment that may have succeeded. Expired payments older than 7 days are excluded from the attempt count. |
| Documents | NRC or Passport upload is mandatory. Requirements vary by program and must be validated defensively |
| Document verification SLA | Documents pending verification beyond the configurable SLA threshold (default 5 days) trigger admin notifications. Escalation at 2x threshold. |
| Grading | Zambian ECZ grading semantics must remain correct in admissions |
| Audit | Administrative and automation state changes require audit coverage |
| Withdrawal | Students can withdraw from submitted/under_review/waitlisted. Withdrawal is terminal, decrements enrollment, and triggers waitlist promotion. |
| Waitlist | Auto-promotion by position order when spots open. Admin can override order (logged as WAITLIST_ORDER_OVERRIDE). |
| Conditional admission | Conditions have deadlines. All must be met/waived for enrollment. Expired conditions trigger auto-rejection. |
| Late applications | Accepted within grace period after deadline. Flagged as late. May require late fee payment. |
| Enrollment confirmation | Approved students must confirm by deadline (academic calendar or default 14 days). Unconfirmed spots released to waitlist. |
| Fee waivers | Super admin can grant full/partial waivers. Full waivers set payment to force_approved. |
| Batch operations | Max 25 per batch, all-or-nothing validation, SHA-256 confirmation token required. |
| Amendments | Students can request changes to personal fields (max 3 pending). Admin approval required. |
| Multi-intake policy | Configurable: unrestricted (default), single_active (one active app per program), waitlist_cascade (auto-carry to next intake). |
| Communication templates | All notifications and emails use configurable templates with `{{variable}}` substitution. Fallback to defaults if template missing. |
| Password reset | Token-based, time-bound, single-use, and rate-limited |
| Auth | Cookie-based auth remains the intended browser model |
| Outreach safety | Jobs-ops must avoid duplicate spammy outreach and must not bypass approval controls for risky sends |
| Error alerting | Error notifications default to `***REMOVED***` (via `ERROR_ALERT_EMAIL` env var) unless explicitly overridden |

## Security Posture

| Layer | Current Expectation |
|-------|---------------------|
| Transport | TLS only, strict transport headers in production |
| Auth | HTTP-only cookies, refresh rotation, Django-managed signing, JWT middleware fully implemented. Access tokens: 30 min, refresh tokens: 7 days with Redis JTI blacklisting. |
| RBAC | Role hierarchy: super_admin > admin > reviewer > student. Admins cannot assign roles higher than their own. Self-deactivation is prevented. Batch imports enforce role-level validation. |
| CSRF | Required on state-changing requests; enforced in `JWTCookieAuthentication._enforce_csrf()` with exempt patterns for unauthenticated endpoints. CSRF tokens are in-memory only on the frontend; bootstrap session call uses `?refresh_csrf=1` to recover after page refresh. Cross-origin recovery uses query params (not custom headers) to avoid CORS preflight issues. |
| Validation | Validate every input at the API boundary |
| File uploads | Validate content type and file shape defensively |
| Secrets | Credentials must be environment-backed and masked in logs. Only the example templates are tracked in git (`.env.example`, `.env.scripts.example`, `apps/admissions/.env.example`, `backend/.env.example`, `deploy/.env.prod.example`) — all real env files are gitignored. |
| Audit | Keep audit trails while avoiding PII in logs. Batch user imports are audit-logged. Admin user modifications are audit-logged with encrypted network context. |
| URL safety | Prevent open redirects and unsafe external URL handling |
| Automation safety | Respect approval thresholds, domain policies, and send caps |
| Error monitoring | GlitchTip (Sentry-compatible) via `sentry-sdk` and `@sentry/react` |
| Payment review | `ApplicationReviewView` payment gate checks the full resolved payment status set (`successful`, `force_approved`, `verified`, `paid`, `deferred`) before allowing approval. |

## Working Assumptions For Changes

When modifying code, always verify:

- Which package you are changing: `apps/admissions`, `apps/jobs-ops`, `backend`, or `shared`
- Whether the code follows the `/api/v1/` REST contract
- Whether the change affects draft persistence, auth cookies, CSRF, uploads, outbound messaging, or admin actions
- Whether the change is safe on mobile and degraded networks
- Whether new env/config requirements belong in backend env files and supporting steering/docs
- Whether you need to update frontend validation, backend tests, or both

## Development Guardrails

- All backend work targets `backend/` with routes under `/api/v1/`.
- Frontend API calls should use app-local clients or service modules with resource-style REST paths.
- If a task spans frontend and backend, check both sides before assuming parity.
- Keep steering files aligned with the real repo state, not with earlier planning assumptions.
- Leave unrelated existing worktree changes untouched unless the task explicitly requires them.

## Performance Conventions

- The app uses a dark-themed 3-dots preloader in `index.html` (renders before any JS loads). Slow-load message appears after 5 seconds.
- `<link rel="preconnect" href="***REMOVED***" crossorigin />` is in `index.html` for early TLS handshake.
- Speculative prefetching (`src/lib/speculativePrefetch.ts`) preloads data during dead time: email blur → workspace chunks, login success → catalog + profile, dashboard mount → wizard chunk.
- Route chunk prefetching uses `requestIdleCallback` with `setTimeout` fallback. Network-aware: skips on `saveData` or 2G.
- Data freshness is handled by React Query polling: Dashboard uses `useStudentDashboardPolling` (fingerprint deduplication), NotificationBell uses `useNotificationPolling` (60-second interval with tab-visibility pause).
- Intake records are auto-created by `intake_manager_task` (daily 04:00 UTC) following the Jan/Jul pattern with 11-month lead time.
