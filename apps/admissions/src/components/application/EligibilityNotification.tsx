import { AlertTriangle, CheckCircle, Info } from 'lucide-react'
import type { EligibilityResult } from '@/lib/eligibilityEngine'
import { STATUS_TONES } from '@/lib/statusTone'

interface EligibilityNotificationProps {
  eligibility: EligibilityResult
  programName?: string
}

/**
 * The chips inside the panel are outlined, never filled (fixall F2.9, the task 35.1
 * sign-off note): the panel is already the one tinted surface inside the step's card,
 * so a filled chip or box inside it is a tint inside a tint. The chip's words carry its
 * meaning; colour adds none.
 */
const CHIP_CLASSES = 'rounded-full border border-border/60 px-2 py-0.5 text-sm sm:text-xs font-medium text-foreground'

export function EligibilityNotification({ eligibility, programName }: EligibilityNotificationProps) {
  if (!eligibility) return null

  const { eligible, message, score, regulatoryBody, recommendations, canProceed } = eligibility
  const tone = STATUS_TONES[eligible ? 'success' : 'warning']

  return (
    <div
      data-testid="eligibility-notification"
      // Tint only, from the status-tone map: this sits inside the wizard's card
      // (task 31.3, R21.5); the icon and the heading carry the status too.
      className={`rounded-lg p-4 animate-fade-in ${tone.tint}`}
    >
      <div className="flex items-start gap-3">
        <div className="flex-shrink-0 mt-0.5">
          {/* The status-tone map's icon colour, beside the "Eligible"/"Advisory" heading. */}
          {eligible ? (
            <CheckCircle className={`h-5 w-5 ${tone.icon}`} aria-hidden="true" />
          ) : (
            <AlertTriangle className={`h-5 w-5 ${tone.icon}`} aria-hidden="true" />
          )}
        </div>
        
        <div className="flex-1 min-w-0">
          {/*
            The heading row wraps (task 22.5). Unwrapped, its minimum width was the
            heading's longest word plus both badges: wider than this column on a
            390 px phone once the font is wider than Inter, as DejaVu Sans is on the
            CI runner (Inter is not shipped, so the font is whatever the device has).
            That widened the whole step past the card's edge. Now the badges move to
            the next line.
          */}
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1 mb-2">
            <h3 className={`min-w-0 break-words font-semibold ${
              eligible ? 'text-accent-foreground' : 'text-accent-foreground'
            }`}>
              {eligible ? 'Eligible' : 'Advisory'} {programName ? `for ${programName}` : ''}
            </h3>
            
            {score !== undefined && (
              <span data-text-role="caption" className={CHIP_CLASSES}>
                Score: {score}%
              </span>
            )}
            
            {regulatoryBody && (
              // Was violet text on a filled chip, the only purple in the student wizard
              // (fixall F2.9).
              <span data-text-role="caption" className={CHIP_CLASSES}>
                {regulatoryBody}
              </span>
            )}
          </div>
          
          {/*
            The advisory message is `text-foreground`, the status-tone map's label
            colour (task 23.1, R18.2), not `text-yellow-700`: amber on the warning
            tint measured 4.3:1 (#a16207 on #f8eee6), under AA's 4.5:1. axe reports it
            whenever the panel has rendered before the scan (task 22.5).
          */}
          <p className={`text-base sm:text-sm mb-2 ${
            eligible ? 'text-accent-foreground' : 'text-foreground'
          }`}>
            {message}
          </p>
          
          {eligibility.competitivenessLevel && (
            <div data-text-role="caption" className={`mb-3 inline-block ${CHIP_CLASSES}`}>
              {eligibility.competitivenessLevel}
            </div>
          )}

          {!eligible && canProceed && (
            // No box of its own (fixall F2.9): it was a `bg-primary/5` box inside the
            // tinted panel, and its text was `text-primary-foreground`, white on that
            // near-white tint. The Info icon replaces the "✓" glyph it opened with.
            <div className="mb-3 flex items-start gap-2">
              <Info className={`h-4 w-4 flex-shrink-0 mt-0.5 ${STATUS_TONES.info.icon}`} aria-hidden="true" />
              <div data-text-role="caption" className="text-sm sm:text-xs text-foreground">
                <p className="font-medium mb-1">You can still proceed with your application</p>
                <p>
                  The admissions committee reviews all applications. Consider alternative entry routes or improving grades for better competitiveness.
                </p>
              </div>
            </div>
          )}

          {recommendations && recommendations.length > 0 && (
            <div className="space-y-1 mb-2">
              <p className="text-base sm:text-sm font-medium text-foreground">Recommendations:</p>
              <ul className="space-y-1">
                {recommendations.map((rec, index) => (
                  <li key={index} className="flex items-start gap-2 text-base sm:text-sm text-foreground">
                    <span className="text-foreground mt-0.5">•</span>
                    <span>{rec}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          
          {eligibility.alternativePathways && eligibility.alternativePathways.length > 0 && (
            // No box of its own and no violet text (fixall F2.9): it was a tinted box
            // with violet text inside the tinted panel.
            <div className="mt-2">
              <p className="text-base sm:text-sm font-medium text-foreground mb-1">Alternative Entry Routes:</p>
              <ul className="space-y-1">
                {eligibility.alternativePathways.map((pathway, index) => (
                  <li key={index} className="text-base sm:text-sm text-foreground">
                    • {pathway}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
