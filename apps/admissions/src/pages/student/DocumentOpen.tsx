/**
 * `/student/documents/open`: the one place a student's View/Open control lands.
 *
 * SJR task 3.17 (R5-a, clauses 2.21 and 2.25; findings B-01 and B-07). A stored
 * link is a signature with a lifetime, so no control in the student UI links to
 * one. Each is a plain anchor to this page, which asks the platform for a fresh
 * URL at the moment it is opened and then replaces itself with that URL. The
 * anchor needs no code after an await, so a popup blocker has nothing to block.
 *
 * The route is `student`-guarded, so its guard restores an expired session before
 * any redirect (R8-a): a tab opened long after sign-in recovers instead of
 * showing Sign in.
 *
 * It only reads. Preparing an official document stays on the page that offered
 * the "Prepare" control, so opening a link can never start work or take a payment.
 *
 * Logging records the kind, code and status of a failure and never an id, URL or
 * filename.
 *
 * After the hand-off (fixall F2.7, finding W2-R1-7, decided 2026-11-30 under the
 * owner's full approval). A browser that can show the document replaces this page with
 * it. One that cannot (no PDF viewer, as on many phones and in Playwright's headless
 * shell) saves it as a download and stays here, and this page used to keep saying
 * "Opening your document…" forever. So once the URL has been handed to the browser and
 * the page is still here {@link DOCUMENT_HANDED_OFF_AFTER_MS} later, it says what
 * happened, that the document was sent to the browser and may be in the downloads, and
 * offers "Open it again", which signs a fresh URL and hands it over again. The status
 * line is one element throughout, so the change is announced, and the button keeps
 * focus through a reopen.
 */
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { AlertTriangle, ArrowLeft, FileText, Loader2, Mail, RotateCcw } from 'lucide-react'

import { Seo } from '@/components/seo/Seo'
import { Button } from '@/components/ui/Button'
import { PageShell } from '@/components/ui/PageShell'
import { usePortalBrand } from '@/hooks/usePortalBrand'
import {
  isNavigableUrl,
  parseDocumentOpenSearch,
  type DocumentOpenTarget,
} from '@/lib/documentOpen'
import { logger } from '@/lib/logger'
import { isRateLimitedError, rateLimitMessage, retryAfterOf } from '@/lib/rateLimitCopy'
import { resolveTenantSupportContact } from '@/lib/tenantSupport'
import { pathFor } from '@/routes/routeRegistry'
import { documentService } from '@/services/documents'
import { officialDocumentService } from '@/services/officialDocuments'

/**
 * What the page is showing. `opening` and a `reopening` hand-off are the only states
 * that navigate away. `handed_off` is a page the browser did not replace after it was
 * given the document's URL (fixall F2.7).
 */
type OpenState =
  | { kind: 'opening' }
  | { kind: 'handed_off'; reopening: boolean }
  | { kind: 'invalid' }
  | { kind: 'not_found' }
  | { kind: 'unavailable' }
  | { kind: 'rate_limited'; message: string }
  | { kind: 'not_prepared'; message: string; retry: boolean }

export const DOCUMENT_LINK_UNAVAILABLE_CODE = 'DOCUMENT_LINK_UNAVAILABLE'

/**
 * How long after handing the URL to the browser the page says it did (fixall F2.7). A
 * browser that shows the document has replaced this page by then; one that saved it
 * as a download has started that download.
 */
export const DOCUMENT_HANDED_OFF_AFTER_MS = 2_500

/** What the page says once the browser has been given the document (fixall F2.7). */
export const DOCUMENT_HANDED_OFF_MESSAGE = 'Your document was sent to your browser.'
export const DOCUMENT_HANDED_OFF_DETAIL = "If it didn't open in this tab, look for it in your downloads."

class OpenOutcome extends Error {
  constructor(readonly state: OpenState) {
    super(state.kind)
  }
}

function statusOf(error: unknown): number | null {
  const status = (error as { status?: unknown } | null)?.status
  return typeof status === 'number' ? status : null
}

function codeOf(error: unknown): string | null {
  const code = (error as { code?: unknown } | null)?.code
  return typeof code === 'string' ? code : null
}

/** Resolve a target to a URL that can be opened now, or throw an {@link OpenOutcome}. */
async function resolveOpenUrl(target: DocumentOpenTarget): Promise<string> {
  if (target.kind === 'document') {
    const result = await documentService.getSignedUrl(target.documentId)
    if (isNavigableUrl(result?.url)) return result.url
    throw new OpenOutcome({ kind: 'unavailable' })
  }

  if (target.kind === 'legacy') {
    const rows = (await documentService.listByApplication(target.applicationId)) as Array<{
      id?: unknown
      file_url?: unknown
    }>
    const wanted = `legacy:${target.documentType}:${target.applicationId}`
    const row = rows.find((candidate) => candidate?.id === wanted)
    if (!row) throw new OpenOutcome({ kind: 'not_found' })
    if (isNavigableUrl(row.file_url)) return row.file_url
    throw new OpenOutcome({ kind: 'unavailable' })
  }

  const document = await officialDocumentService.getOfficialDocument(
    target.applicationId,
    target.documentType,
  )
  if (!document) throw new OpenOutcome({ kind: 'unavailable' })
  if (document.status === 'ready') {
    if (document.error_code === DOCUMENT_LINK_UNAVAILABLE_CODE) {
      throw new OpenOutcome({ kind: 'unavailable' })
    }
    if (isNavigableUrl(document.download_url)) return document.download_url
    throw new OpenOutcome({ kind: 'unavailable' })
  }
  switch (document.status) {
    case 'queued':
      throw new OpenOutcome({
        kind: 'not_prepared',
        message: 'This document is still being prepared. Try again in a moment.',
        retry: true,
      })
    case 'failed':
      throw new OpenOutcome({
        kind: 'not_prepared',
        message: "This document couldn't be prepared. Go back to your application and prepare it again.",
        retry: false,
      })
    case 'setup_required':
      throw new OpenOutcome({
        kind: 'not_prepared',
        message: "This document isn't available yet. The admissions office has been told.",
        retry: false,
      })
    default:
      throw new OpenOutcome({
        kind: 'not_prepared',
        message: "This document hasn't been prepared yet. Go back to your application and prepare it first.",
        retry: false,
      })
  }
}

function classify(error: unknown): OpenState {
  if (error instanceof OpenOutcome) return error.state
  if (isRateLimitedError(error)) {
    return { kind: 'rate_limited', message: rateLimitMessage(retryAfterOf(error)) }
  }
  const status = statusOf(error)
  if (status === 404 || codeOf(error) === 'NOT_FOUND') return { kind: 'not_found' }
  // 5xx, a network error and DOCUMENT_LINK_UNAVAILABLE are all "try again".
  return { kind: 'unavailable' }
}

function BackToStatusLink() {
  return (
    <Button asChild variant="outline" className="min-h-touch gap-2">
      <Link to={pathFor('student.status')}>
        <ArrowLeft className="h-4 w-4" aria-hidden="true" />
        Back to Application Status
      </Link>
    </Button>
  )
}

/** Only rendered in a failure state, so the tenant context is read only when needed. */
function SupportContact() {
  const { brandName, supportEmail } = usePortalBrand()
  const support = resolveTenantSupportContact({
    supportEmail,
    brandName,
    purpose: 'official_document',
    subject: 'Document request',
  })
  return (
    <div className="space-y-2">
      <p className="text-base sm:text-sm text-muted-foreground">{support.description}</p>
      <Button asChild variant="ghost" className="min-h-touch gap-2">
        {support.isExternal ? (
          <a href={support.href}>
            <Mail className="h-4 w-4" aria-hidden="true" />
            {support.label}
          </a>
        ) : (
          <Link to={support.href}>
            <Mail className="h-4 w-4" aria-hidden="true" />
            {support.label}
          </Link>
        )}
      </Button>
    </div>
  )
}

export default function DocumentOpen() {
  const [searchParams] = useSearchParams()
  const target = useMemo(() => parseDocumentOpenSearch(searchParams), [searchParams])
  const [attempt, setAttempt] = useState(0)
  const [state, setState] = useState<OpenState>(target ? { kind: 'opening' } : { kind: 'invalid' })

  useEffect(() => {
    if (!target) {
      setState({ kind: 'invalid' })
      return undefined
    }
    let cancelled = false
    let handedOffTimer: ReturnType<typeof setTimeout> | null = null
    // "Open it again" keeps the hand-off panel, with its button busy, rather than
    // going back to the first spinner: the button the student pressed stays put.
    setState((current) =>
      current.kind === 'handed_off' ? { kind: 'handed_off', reopening: true } : { kind: 'opening' },
    )
    resolveOpenUrl(target)
      .then((url) => {
        if (cancelled) return
        window.location.replace(url)
        // Still here after a moment: the browser kept this page, so it saved the
        // document rather than showing it (fixall F2.7).
        handedOffTimer = setTimeout(() => {
          if (!cancelled) setState({ kind: 'handed_off', reopening: false })
        }, DOCUMENT_HANDED_OFF_AFTER_MS)
      })
      .catch((error: unknown) => {
        if (cancelled) return
        const next = classify(error)
        logger.info('[document-open] failed', {
          kind: target.kind,
          code: codeOf(error) ?? next.kind,
          status: statusOf(error),
        })
        setState(next)
      })
    return () => {
      cancelled = true
      if (handedOffTimer) clearTimeout(handedOffTimer)
    }
  }, [target, attempt])

  const retry = useCallback(() => setAttempt((current) => current + 1), [])
  const reopening = state.kind === 'handed_off' && state.reopening

  return (
    <PageShell title="Your document" tone="student" maxWidth="md">
      <Seo title="Opening your document" description="Opening your document." path="/student/documents/open" noindex />
      <div className="space-y-4" data-testid="document-open">
        {(state.kind === 'opening' || state.kind === 'handed_off') && (
          <div className="space-y-3">
            {/* One status line for both states, so the change is announced (fixall F2.7). */}
            <p role="status" aria-live="polite" className="flex items-start gap-2 text-base sm:text-sm text-foreground">
              {state.kind === 'opening' ? (
                <>
                  <Loader2 className="mt-0.5 h-4 w-4 shrink-0 animate-spin motion-reduce:animate-none" aria-hidden="true" />
                  Opening your document…
                </>
              ) : (
                <>
                  <FileText className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                  {DOCUMENT_HANDED_OFF_MESSAGE}
                </>
              )}
            </p>
            {state.kind === 'handed_off' && (
              <>
                <p className="text-base sm:text-sm text-muted-foreground">{DOCUMENT_HANDED_OFF_DETAIL}</p>
                <div className="flex flex-col gap-2 sm:flex-row">
                  {/* `aria-disabled` while reopening, so the pressed button keeps focus. */}
                  <Button
                    onClick={reopening ? undefined : retry}
                    variant="secondary"
                    className="min-h-touch gap-2 aria-disabled:cursor-not-allowed aria-disabled:opacity-50"
                    {...(reopening ? { 'aria-disabled': true } : {})}
                  >
                    {reopening ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin motion-reduce:animate-none" aria-hidden="true" />
                        Opening your document…
                      </>
                    ) : (
                      <>
                        <RotateCcw className="h-4 w-4" aria-hidden="true" />
                        Open it again
                      </>
                    )}
                  </Button>
                  <BackToStatusLink />
                </div>
              </>
            )}
          </div>
        )}

        {state.kind === 'invalid' && (
          <div className="space-y-3" role="alert">
            <p className="flex items-start gap-2 text-base sm:text-sm font-medium text-foreground">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden="true" />
              This link isn&apos;t valid.
            </p>
            <BackToStatusLink />
          </div>
        )}

        {state.kind === 'not_found' && (
          <div className="space-y-3" role="alert">
            <p className="flex items-start gap-2 text-base sm:text-sm font-medium text-foreground">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden="true" />
              This document isn&apos;t available. It may have been replaced or removed.
            </p>
            <BackToStatusLink />
          </div>
        )}

        {state.kind === 'unavailable' && (
          <div className="space-y-3" role="alert">
            <p className="flex items-start gap-2 text-base sm:text-sm font-medium text-foreground">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden="true" />
              This file can&apos;t be opened right now.
            </p>
            <div className="flex flex-col gap-2 sm:flex-row">
              <Button onClick={retry} variant="secondary" className="min-h-touch gap-2">
                <RotateCcw className="h-4 w-4" aria-hidden="true" />
                Retry
              </Button>
              <BackToStatusLink />
            </div>
            <SupportContact />
          </div>
        )}

        {state.kind === 'rate_limited' && (
          <div className="space-y-3" role="alert">
            <p className="flex items-start gap-2 text-base sm:text-sm font-medium text-foreground">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden="true" />
              {state.message}
            </p>
            <div className="flex flex-col gap-2 sm:flex-row">
              <Button onClick={retry} variant="secondary" className="min-h-touch gap-2">
                <RotateCcw className="h-4 w-4" aria-hidden="true" />
                Retry
              </Button>
              <BackToStatusLink />
            </div>
          </div>
        )}

        {state.kind === 'not_prepared' && (
          <div className="space-y-3" role="alert">
            <p className="flex items-start gap-2 text-base sm:text-sm font-medium text-foreground">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden="true" />
              {state.message}
            </p>
            <div className="flex flex-col gap-2 sm:flex-row">
              {state.retry && (
                <Button onClick={retry} variant="secondary" className="min-h-touch gap-2">
                  <RotateCcw className="h-4 w-4" aria-hidden="true" />
                  Retry
                </Button>
              )}
              <BackToStatusLink />
            </div>
          </div>
        )}
      </div>
    </PageShell>
  )
}
