import React from 'react'
import { ArrowLeft } from '@/components/icons'
import { cn } from '@/lib/utils'
import { designTokens } from '@/design-system/tokens'

export interface MobilePageHeaderProps {
  title: string
  showBack?: boolean
  onBack?: () => void
  actions?: React.ReactNode
  /**
   * A persistent scope label, e.g. "Platform admin · all schools" (task 30.5,
   * R17.8). When set, the bar uses the dark `adminColors.text` surface so the
   * super-admin shell is visibly distinct from the tenant-admin one.
   */
  scopeLabel?: string
  className?: string
}

/** The header's height, published on the root element for the page's top offset. */
const HEADER_MEASURED_HEIGHT_PROPERTY = '--mobile-header-measured-height'

/**
 * Whether the title (and the scope label, when there is one) fits on one line
 * between the back slot and the actions, or must take a row of its own
 * (fixall F2.3). `needed` is the widest one-line text and `free` the width left
 * for it; half a pixel of slack absorbs sub-pixel layout.
 */
export function mobileHeaderNeedsTwoRows({ needed, free }: { needed: number; free: number }): boolean {
  if (!(needed > 0)) return false
  return needed > free + 0.5
}

/**
 * The mobile page header: back, title, actions (fixall F2.3).
 *
 * The title used to be one truncated line in a fixed 64 px bar between a 3.5 rem
 * back slot and the actions. With enlarged text the slot and the title grew while
 * the bar did not: at a 24 px root font "Dashboard" read "Das…", at 32 px it was cut
 * to "D" and the profile control was drawn over it (finish-2026-11-21 report).
 *
 * Now the title is never truncated. While it fits on one line beside the controls
 * the bar is the same single row as before; when it does not, the controls keep the
 * first row and the title takes a full-width row of its own below them, wrapping
 * between words if it must. The decision is measured on an invisible one-line copy
 * of the text, so it does not depend on the layout it chooses. The chrome (the back
 * slot, the padding, the 64 px floor) is in pixels, so enlarged text grows the
 * title, not the space around it, and at the default text size the bar is exactly
 * the 64 px row it was.
 *
 * The header is fixed, so the bar publishes its height as
 * `--mobile-header-measured-height`; `--mobile-header-offset` (`index.css`) is what
 * the page reserves above its content (`AppLayout`'s `main`), so a taller header
 * never covers the page.
 */
export function MobilePageHeader({
  title,
  showBack,
  onBack,
  actions,
  scopeLabel,
  className,
}: MobilePageHeaderProps) {
  const dark = Boolean(scopeLabel)
  const headerRef = React.useRef<HTMLElement>(null)
  const leadRef = React.useRef<HTMLDivElement>(null)
  const titleRef = React.useRef<HTMLDivElement>(null)
  const actionsRef = React.useRef<HTMLDivElement>(null)
  const measureRef = React.useRef<HTMLDivElement>(null)
  const [twoRows, setTwoRows] = React.useState(false)

  React.useLayoutEffect(() => {
    const header = headerRef.current
    const lead = leadRef.current
    const titleBox = titleRef.current
    const actionsBox = actionsRef.current
    const measure = measureRef.current
    if (!header || !lead || !titleBox || !actionsBox || !measure) return undefined
    const root = document.documentElement
    const update = () => {
      const titleStyle = getComputedStyle(titleBox)
      const padding = (parseFloat(titleStyle.paddingLeft) || 0) + (parseFloat(titleStyle.paddingRight) || 0)
      const headerStyle = getComputedStyle(header)
      const headerPadding =
        (parseFloat(headerStyle.paddingLeft) || 0) + (parseFloat(headerStyle.paddingRight) || 0)
      const free =
        header.clientWidth - headerPadding - lead.getBoundingClientRect().width - actionsBox.getBoundingClientRect().width - padding
      const needed = Math.max(
        0,
        ...Array.from(measure.children).map((child) => child.getBoundingClientRect().width),
      )
      const next = mobileHeaderNeedsTwoRows({ needed, free })
      setTwoRows((current) => (current === next ? current : next))
      const height = header.getBoundingClientRect().height
      if (height > 0) root.style.setProperty(HEADER_MEASURED_HEIGHT_PROPERTY, `${Math.ceil(height)}px`)
      else root.style.removeProperty(HEADER_MEASURED_HEIGHT_PROPERTY)
    }
    update()
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(update)
    observer?.observe(header)
    observer?.observe(lead)
    observer?.observe(actionsBox)
    for (const copy of Array.from(measure.children)) observer?.observe(copy)
    return () => {
      observer?.disconnect()
      root.style.removeProperty(HEADER_MEASURED_HEIGHT_PROPERTY)
    }
  }, [title, scopeLabel])

  const titleTextClass = cn(
    'text-base font-bold tracking-tight',
    dark ? 'text-white' : 'text-foreground',
  )

  return (
    <header
      ref={headerRef}
      className={cn(
        'fixed left-0 right-0 top-0 z-40 grid min-h-[64px] grid-cols-[56px_minmax(0,1fr)_auto] items-center py-[4px] md:hidden',
        dark ? 'border-b border-transparent shadow-sm' : 'border-b border-border/60 bg-background shadow-sm',
        className
      )}
      style={dark ? { backgroundColor: designTokens.colors.admin.text } : undefined}
      data-shell-scope={dark ? 'platform' : undefined}
      data-title-layout={twoRows ? 'two-rows' : 'one-row'}
    >
      {/*
        The invisible one-line copies the layout is decided on (fixall F2.3): the
        title, and the scope label when there is one, in the classes they render
        with. Zero size, `visibility: hidden` and hidden from assistive technology.
      */}
      <div
        ref={measureRef}
        className="pointer-events-none invisible absolute left-0 top-0 flex h-0 w-0 overflow-hidden"
        aria-hidden="true"
      >
        {/* Generated content (`::before`), not text nodes: no second copy of the title to match. */}
        <span
          className={cn('flex-none whitespace-nowrap before:content-[attr(data-label)]', titleTextClass)}
          data-label={title}
        />
        {dark && (
          <span
            className="flex-none whitespace-nowrap text-xs font-semibold before:content-[attr(data-label)]"
            data-label={scopeLabel}
          />
        )}
      </div>

      {/* Left: back button or spacer */}
      <div ref={leadRef} className="col-start-1 row-start-1 flex items-center justify-center">
        {showBack ? (
          <button
            type="button"
            onClick={onBack}
            className={cn(
              'flex min-h-touch min-w-touch items-center justify-center rounded-lg transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2',
              dark ? 'text-white hover:bg-white/10' : 'text-foreground hover:bg-accent'
            )}
            aria-label="Go back"
          >
            <ArrowLeft className="h-5 w-5" />
          </button>
        ) : null}
      </div>

      {/*
        Center: the page title as a **label, not a heading** (GATE-13.3-08, 13.6
        §8.1 item L6; WCAG 1.3.1).
        
        This was an `h2`, and because the header is rendered before `main` in the
        shell it was the *first* heading in the document — so every authenticated
        surface opened `h2 -> h1`, which task 13.3 measured on the dashboard, the
        status workspace and the payment page. One shell-level cause, three
        surfaces.
        
        A page has one accessible title and `PageShell` already renders it as the
        `h1`. This bar restates it for orientation on a 64 px mobile header, which
        is a label's job: as a `<p>` the text is unchanged, still announced in
        reading order, and no longer a second — earlier, higher — heading competing
        with the page's own. `aria-hidden` would be wrong (a sighted screen-magnifier
        user reads it); demoting it to `h3` would still precede the `h1`.

        It is never truncated (fixall F2.3): on one line in the middle column while
        it fits there, otherwise on a full-width row below the controls.
      */}
      <div
        ref={titleRef}
        className={cn(
          'min-w-0 px-[8px] text-center',
          twoRows ? 'col-span-3 col-start-1 row-start-2 pb-[4px]' : 'col-start-2 row-start-1'
        )}
      >
        {dark && (
          <p className={cn('text-xs font-semibold text-white', twoRows ? 'break-words' : 'whitespace-nowrap')}>
            {scopeLabel}
          </p>
        )}
        <p className={cn(titleTextClass, twoRows ? 'break-words' : 'whitespace-nowrap')}>{title}</p>
      </div>

      {/* Right: actions slot or spacer */}
      <div
        ref={actionsRef}
        className="col-start-3 row-start-1 flex min-w-touch flex-shrink-0 items-center justify-end pr-[8px]"
      >
        {actions}
      </div>
    </header>
  )
}
