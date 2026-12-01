/**
 * "Draft restored successfully", in the page rather than over it (fixall F2.9; the
 * task 35.1 visual sign-off pack's first note, decided 2026-11-30 under the owner's
 * full approval).
 *
 * The wizard used to raise this as a toast on every resume. The toast layer is fixed to
 * the top of the viewport, so at 390x844 it lay over the step's heading and at
 * 1440x900 over the Still needed panel's heading, for its five seconds, on every
 * wizard screen. It is now a line in the page's own flow, above the progress summary,
 * so it covers nothing:
 *
 * - **dismissible**: a 44 px "Dismiss this message" control, and it also goes when the
 *   student moves to another step (the page clears it);
 * - **announced**: a polite live region that is in the page before its text arrives, so
 *   a screen reader reads it (a region that arrives with its text already in it is
 *   often not read). The visible line carries no live role, so it is read once.
 *
 * It appears in the same render as the step it sits above (the wizard shows its
 * skeleton until the draft load ends, fixall F2.8), so it moves nothing when it
 * appears. Status colour is paired with an icon and the words (R21.2).
 */
import { useEffect, useState } from 'react'
import { CheckCircle, X } from 'lucide-react'

import { STATUS_TONES, toneSurfaceClasses } from '@/lib/statusTone'

export interface WizardDraftNoticeProps {
  /** The message to show, or `null` for none. */
  message: string | null
  onDismiss: () => void
}

export function WizardDraftNotice({ message, onDismiss }: WizardDraftNoticeProps) {
  const [announced, setAnnounced] = useState('')
  useEffect(() => {
    setAnnounced(message ?? '')
  }, [message])

  return (
    <>
      <p
        role="status"
        aria-live="polite"
        aria-atomic="true"
        className="sr-only"
        data-testid="wizard-draft-notice-announcer"
      >
        {announced}
      </p>
      {message && (
        <div
          data-testid="wizard-draft-notice"
          className={`flex items-center justify-between gap-2 rounded-lg border pl-4 pr-1 ${toneSurfaceClasses('success')}`}
        >
          <p className="flex min-w-0 items-start gap-2 py-2.5 text-base sm:text-sm">
            <CheckCircle className={`mt-0.5 h-4 w-4 shrink-0 ${STATUS_TONES.success.icon}`} aria-hidden="true" />
            <span className="min-w-0 break-words">{message}</span>
          </p>
          <button
            type="button"
            onClick={onDismiss}
            aria-label="Dismiss this message"
            className="inline-flex min-h-touch min-w-touch shrink-0 items-center justify-center rounded-md text-foreground transition-colors hover:bg-foreground/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 motion-reduce:transition-none"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
      )}
    </>
  )
}
