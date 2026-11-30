/**
 * Bottom Navigation Component
 *
 * Mobile-optimized bottom navigation with safe area support and route prefetching.
 * Provides primary navigation actions for mobile users.
 *
 * Requirements: 4.1, 4.2, 10.5
 */

import React from 'react'
import { Link, useLocation } from 'react-router-dom'
import { cn } from '@/lib/utils'
import {
  MoreHorizontal,
} from 'lucide-react'
import { useSafeArea } from './SafeAreaProvider'
import { usePrefetch } from '@/hooks/usePrefetch'
import { navLabelFor, pathFor, routeById, type ProductRouteDefinition } from '@/routes/routeRegistry'

export interface BottomNavItem {
  /** Route path */
  href: string
  /** Display label */
  label: string
  /** Icon component */
  icon: React.ComponentType<{ className?: string }>
  /** Whether this item requires authentication */
  requiresAuth?: boolean
  /** Badge count (optional) */
  badge?: number
  /** Optional click handler for non-route actions */
  onClick?: () => void
  /** Optional paths that should count as active (nested route support) */
  activeMatchPaths?: string[]
}

interface BottomNavigationProps {
  /** Navigation items */
  items?: BottomNavItem[]
  /** Additional class names */
  className?: string
  /** Whether user is authenticated */
  isAuthenticated?: boolean
  /** Custom active route checker */
  isActiveRoute?: (href: string) => boolean
  /** Enable overflow mode with max 4 visible tabs and a More menu */
  overflowMode?: boolean
  /** Max number of primary items visible when overflow mode is active */
  maxPrimaryItems?: number
}

const MAX_NAV_ITEMS = 4

/**
 * `ACTIVE_ITEM_TOKENS` — why the active item is `accent` and not `primary/10`
 * (GATE-13.3-12, task 13.6 §8.1 item L6).
 *
 * The active tab used to be `bg-primary/10 text-primary`, and axe reported
 * `color-contrast` (serious, WCAG 1.4.3) on its label: `--color-primary` over a 10 %
 * wash of itself on white measures **4.49 : 1**, marginally under AA's 4.5, and the
 * label is 10-12 px so no large-text allowance applies. The *More* overflow button
 * carried the identical pair, and so did five subject chips on the wizard's Education
 * step — nine axe rows from two token misuses.
 *
 * `bg-accent text-accent-foreground` is an existing pair in
 * `src/styles/design-tokens.css`, built for exactly this — a tinted surface with an
 * accessible foreground — and it measures **7.2 : 1**. No token was invented, and the
 * brand signal is unchanged. `aria-current="page"` carries the state non-visually, so
 * the colour is never the only cue.
 *
 * Recorded here as prose rather than beside the class strings because
 * `tests/property/ui-ux-performance-overhaul/uiPrimitives.property.test.ts` scans
 * `className` expressions for hex literals, and it cannot tell a comment from a class
 * — which is a fair trade for a guard that catches raw palette values.
 */
const ACTIVE_ITEM_TOKENS = 'bg-accent text-accent-foreground'

/**
 * `NAV_ROW_CLASSES` and `NAV_ITEM_SIZE_CLASSES`: one row, every item as wide as its
 * whole label, and every item on screen (platform-simplification task 22.5,
 * Requirement 21.2; fixall F2.2, findings W2-R2-1 and W2-R2-2).
 *
 * The bar was a flex row of `flex-1` items. `min-w-[44px]` replaced flexbox's own
 * minimum (the content's width), so every item got an equal share whatever its label
 * measured, and a label that cannot wrap spilled out of its slot. With Inter
 * "My application" needs 83 px of an 83 px slot at 390 px; with DejaVu Sans, the CI
 * runner's fallback font, it needs 99 px, and "My school" needs 67 px of 64. Inter is
 * not shipped, so a student's labels are set in whatever font the device has.
 *
 * Each item starts from the same 44 px basis, grows by an equal share, never shrinks
 * below that basis and is never narrower than its label (`min-w-min`). So the items
 * keep equal widths while the labels fit, and a longer label takes the width it
 * needs from the others. Labels stay whole and on one line (task 31.1 removed
 * truncation).
 *
 * When the labels add up to more than the bar, the bar keeps one row and moves the
 * items that do not fit into More, last item first (priority-plus,
 * `fitBottomNavItems`). Enlarged text does that: with the root font at 150%, DejaVu
 * Sans sets the student's four items in 479 px. Task 22.5 wrapped the row instead,
 * which at 200% text stacked the student's bar three rows high (371 px) and pushed
 * the super admin's More menu above the top of short screens (decided 2026-11-30
 * under the owner's full approval: priority-plus replaces the wrap). The widths come
 * from an invisible copy of every item, so the decision never depends on what is
 * shown, and it is redone whenever the bar or a copy changes size.
 *
 * The bar's own padding and gaps are pixels, not rems, so enlarged text widens the
 * labels and icons without also widening the chrome around them; at the default text
 * size they are the same 8, 4 and 8 px as before.
 *
 * Enlarged text still makes the bar taller than the 64 px
 * `--mobile-bottom-nav-height` token. The bar therefore publishes its measured height
 * as `--bottom-nav-measured-height`, and `--bottom-nav-safe-offset` (`index.css`, the
 * bottom padding `PageShell` reserves) uses whichever is larger, so the end of every
 * page still scrolls clear of the bar.
 */
const NAV_ROW_CLASSES = 'flex min-w-0 flex-nowrap items-center gap-[4px] px-[8px] pt-[8px]'
const NAV_ITEM_SIZE_CLASSES = 'flex-[1_0_44px] min-w-min min-h-[44px]'
const NAV_ITEM_PADDING_CLASSES = 'px-[4px] py-[8px]'
/** The invisible copies the fit is measured on: the same box as an item, without growth. */
const NAV_MEASURE_ITEM_CLASSES = 'flex flex-none flex-col items-center justify-center min-w-[44px] min-h-[44px]'
const NAV_LABEL_CLASSES = 'mt-1 max-w-full whitespace-nowrap text-center text-xs font-semibold leading-tight'
const NAV_MEASURED_HEIGHT_PROPERTY = '--bottom-nav-measured-height'
/** The More menu's distance from the bar and from the top of the screen, in px. */
const MENU_GAP_PX = 12
const MENU_TOP_MARGIN_PX = 8

/**
 * How many items, in their order, the bar shows (priority-plus, fixall F2.2).
 *
 * `widths` are the items' natural widths and `moreWidth` the More button's, in px;
 * `available` is the row's content width and `gap` the gap between two pieces. Every
 * item is shown when all of them fit with no More button. Otherwise the bar shows the
 * longest leading run that fits beside More, at most `limit` items (the count rule:
 * four, or the caller's `maxPrimaryItems`), possibly none. A row that has not been
 * laid out (`available` 0 or less: hidden at `md` and up, or no layout engine) keeps
 * the count rule alone.
 */
export function fitBottomNavItems({
  widths,
  moreWidth,
  available,
  gap,
  limit,
}: {
  widths: number[]
  moreWidth: number
  available: number
  gap: number
  limit: number
}): number {
  const total = widths.length
  const cap = Math.max(0, Math.min(limit, total))
  if (!(available > 0)) return cap
  const rowWidth = (count: number, withMore: boolean) => {
    let width = withMore ? moreWidth : 0
    for (let index = 0; index < count; index += 1) width += widths[index] ?? 0
    const pieces = count + (withMore ? 1 : 0)
    return width + gap * Math.max(0, pieces - 1)
  }
  // Half a pixel of slack for sub-pixel layout.
  const fits = (count: number, withMore: boolean) => rowWidth(count, withMore) <= available + 0.5
  if (cap === total && fits(total, false)) return total
  let count = cap
  while (count > 0 && !fits(count, true)) count -= 1
  return count
}

/** Route-to-import map for prefetching route chunks on hover/focus */
const routeImports: Record<string, () => Promise<unknown>> = {
  [pathFor('student.dashboard')]: () => import('@/pages/student/Dashboard'),
  [pathFor('student.applicationWizard')]: () => import('@/pages/student/applicationWizard/index'),
  [pathFor('student.payment')]: () => import('@/pages/student/Payment'),
  [pathFor('student.interview')]: () => import('@/pages/student/Interview'),
  [pathFor('student.notifications')]: () => import('@/pages/student/NotificationSettings'),
  [pathFor('student.settings')]: () => import('@/pages/student/Settings'),
  [pathFor('admin.dashboard')]: () => import('@/pages/admin/Dashboard'),
  [pathFor('admin.applications')]: () => import('@/pages/admin/Applications'),
  [pathFor('admin.programs')]: () => import('@/pages/admin/Programs'),
  [pathFor('admin.intakes')]: () => import('@/pages/admin/Intakes'),
  [pathFor('admin.users')]: () => import('@/pages/admin/Users'),
  [pathFor('admin.audit')]: () => import('@/pages/admin/AuditTrail'),
  [pathFor('admin.settings')]: () => import('@/pages/admin/Settings'),
}

/** Stable no-op import for routes without a prefetch target */
const noopImport = () => Promise.resolve()

const bottomNavItemFromRoute = (
  route: ProductRouteDefinition,
  options: { label?: string; requiresAuth?: boolean } = {},
): BottomNavItem => ({
  href: route.path,
  label: options.label ?? navLabelFor(route),
  icon: route.nav!.icon,
  requiresAuth: options.requiresAuth,
  activeMatchPaths: route.nav?.activeMatchPaths,
})

export const defaultStudentNavItems: BottomNavItem[] = [
  bottomNavItemFromRoute(routeById('student.dashboard'), { requiresAuth: true }),
  bottomNavItemFromRoute(routeById('student.communications'), { requiresAuth: true }),
  bottomNavItemFromRoute(routeById('student.settings'), { requiresAuth: true }),
]

export const defaultPublicNavItems: BottomNavItem[] = [
  bottomNavItemFromRoute(routeById('public.home')),
  bottomNavItemFromRoute(routeById('public.trackApplication')),
  bottomNavItemFromRoute(routeById('auth.signIn')),
]

/** Individual bottom nav link with prefetch support */
function BottomNavLink({
  item,
  isActive,
  onNavigate,
  role,
}: {
  item: BottomNavItem
  isActive: boolean
  onNavigate?: () => void
  role?: string
}) {
  const Icon = item.icon
  const hasImport = item.href in routeImports
  const prefetch = usePrefetch(routeImports[item.href] ?? noopImport)
  const prefetchProps = hasImport ? prefetch : {}
  // Sized by `NAV_ITEM_SIZE_CLASSES`, not an equal `flex-1` share (task 22.5).
  const baseClassName = cn(
    'flex flex-col items-center justify-center',
    NAV_ITEM_SIZE_CLASSES,
    NAV_ITEM_PADDING_CLASSES,
    'rounded-lg',
    'transition-colors duration-150',
    'touch-manipulation select-none',
    '[-webkit-tap-highlight-color:transparent]',
    // The active item's own tokens — see `ACTIVE_ITEM_TOKENS` above
    // (GATE-13.3-12, 13.6 §8.1 item L6).
    isActive
      ? `${ACTIVE_ITEM_TOKENS} font-semibold`
      : 'text-muted-foreground hover:bg-muted/50 hover:text-foreground',
    'focus:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2'
  )
  /*
    The accessible name, always (GATE-13.3-11, 13.6 §8.1 item L6; R16.1).

    Below 360 px `iconOnly` drops the label span and **nothing replaced it** — no
    `aria-label`, and the icon is decorative — so axe reported `link-name`
    (serious, WCAG 2.4.4 / 4.1.2) on all four items at 320 x 568. That is the one
    width in R16.7's list under the threshold, and it is precisely the width R16.1
    says the student experience is designed at first: the primary navigation stopped
    telling a screen-reader user where anything went, at the design width.

    The label is now on the element unconditionally rather than only when the visual
    span is dropped, because an `aria-label` that matches the visible text is
    correct at every width and a conditional one is a second code path that can
    regress independently.

    Since fixall F2.2 there is no icon-only mode at all: the visible label is shown
    at every width, and an item that has no room moves into More instead.
  */
  const accessibleName = item.badge !== undefined && item.badge > 0
    ? `${item.label} (${item.badge > 99 ? '99+' : item.badge} updates)`
    : item.label

  if (item.onClick) {
    return (
      <button
        type="button"
        onClick={() => {
          item.onClick?.()
          onNavigate?.()
        }}
        className={baseClassName}
        aria-current={isActive ? 'page' : undefined}
        aria-label={accessibleName}
        role={role}
      >
        <div className="relative">
          <Icon className={cn('h-5 w-5', isActive ? 'text-accent-foreground' : 'text-muted-foreground')} aria-hidden="true" />
          {item.badge !== undefined && item.badge > 0 && (
            <span
              aria-hidden="true"
              data-text-role="caption"
              className={cn(
                'absolute -top-1 -right-1',
                'h-5 min-w-5 px-1',
                'flex items-center justify-center',
                'text-sm font-bold leading-none',
                'bg-destructive text-destructive-foreground',
                'rounded-full'
              )}
            >
              {item.badge > 99 ? '99+' : item.badge}
            </span>
          )}
        </div>
        <span aria-hidden="true" className={cn(NAV_LABEL_CLASSES, isActive ? 'text-accent-foreground' : 'text-muted-foreground')}>
          {item.label}
        </span>
      </button>
    )
  }

  return (
    <Link
      to={item.href}
      className={baseClassName}
      aria-current={isActive ? 'page' : undefined}
      aria-label={accessibleName}
      onClick={onNavigate}
      role={role}
      {...prefetchProps}
    >
      <div className="relative">
        <Icon className={cn('h-5 w-5', isActive ? 'text-accent-foreground' : 'text-muted-foreground')} aria-hidden="true" />
        {item.badge !== undefined && item.badge > 0 && (
          <span
            aria-hidden="true"
            data-text-role="caption"
            className={cn(
              'absolute -top-1 -right-1',
              'h-5 min-w-5 px-1',
              'flex items-center justify-center',
              'text-sm font-bold leading-none',
              'bg-destructive text-destructive-foreground',
              'rounded-full'
            )}
          >
            {item.badge > 99 ? '99+' : item.badge}
          </span>
        )}
      </div>
      <span aria-hidden="true" className={cn(NAV_LABEL_CLASSES, isActive ? 'text-accent-foreground' : 'text-muted-foreground')}>
        {item.label}
      </span>
    </Link>
  )
}

/**
 * The invisible copy of one item the fit is measured on (fixall F2.2): the same
 * icon box, label classes and padding as `BottomNavLink`, without growth, so its
 * width is the item's natural width. It is not a control and is hidden from
 * assistive technology; `visibility: hidden` keeps it out of the rendered gate too.
 */
function BottomNavMeasureItem({ label }: { label: string }) {
  // The label is generated content (`::before`), not a text node, so the copy adds no
  // second "Messages" for find-in-page or a text query to match.
  return (
    <span className={cn(NAV_MEASURE_ITEM_CLASSES, NAV_ITEM_PADDING_CLASSES)} data-label={label}>
      <span className="h-5 w-5" />
      <span className={cn(NAV_LABEL_CLASSES, 'before:content-[attr(data-label)]')} data-label={label} />
    </span>
  )
}

/** Bottom Navigation Component */
export function BottomNavigation({
  items,
  className,
  isAuthenticated = false,
  isActiveRoute: customIsActiveRoute,
  overflowMode = false,
  maxPrimaryItems = MAX_NAV_ITEMS,
}: BottomNavigationProps) {
  const location = useLocation()
  const { insets } = useSafeArea()
  const [isMoreOpen, setIsMoreOpen] = React.useState(false)
  const moreButtonRef = React.useRef<HTMLButtonElement>(null)
  const navRef = React.useRef<HTMLElement>(null)
  const rowRef = React.useRef<HTMLDivElement>(null)
  const measureRef = React.useRef<HTMLDivElement>(null)

  const navItems = items || (isAuthenticated ? defaultStudentNavItems : defaultPublicNavItems)
  const visibleItems = navItems.filter(item => !item.requiresAuth || isAuthenticated)

  // The count rule (more than five items, or `overflowMode` past `maxPrimaryItems`,
  // keeps at most four beside More) decides first; the priority-plus fit below can
  // only show fewer (fixall F2.2).
  const primaryItemLimit = Math.min(maxPrimaryItems, MAX_NAV_ITEMS)
  const overflowsByCount = visibleItems.length > 5 || (overflowMode && visibleItems.length > primaryItemLimit)
  const countLimit = overflowsByCount ? Math.min(4, primaryItemLimit) : visibleItems.length
  const [fitCount, setFitCount] = React.useState(countLimit)
  const itemsKey = visibleItems.map((item) => `${item.href}\u0000${item.label}`).join('\u0001')

  const isActiveRoute = customIsActiveRoute || ((href: string) => {
    if (href === '/') return location.pathname === '/'
    return location.pathname.startsWith(href)
  })

  React.useEffect(() => {
    setIsMoreOpen(false)
  }, [location.pathname])

  // One observer for the row and the copies, before paint and again whenever one of
  // them changes size (a resize, a rotation, a larger text setting, a late font):
  //
  // * the bar's own height, from its top border to the end of the item row (its
  //   bottom padding is added by `--bottom-nav-safe-offset`), is published for the
  //   page padding; see `NAV_ROW_CLASSES`;
  // * priority-plus (fixall F2.2): the leading items that fit beside More are shown,
  //   measured on every item's invisible copy.
  React.useLayoutEffect(() => {
    const nav = navRef.current
    const row = rowRef.current
    const measure = measureRef.current
    if (!nav || !row || !measure) return undefined
    const root = document.documentElement
    const publish = () => {
      const height = row.getBoundingClientRect().bottom - nav.getBoundingClientRect().top
      if (height > 0) root.style.setProperty(NAV_MEASURED_HEIGHT_PROPERTY, `${Math.ceil(height)}px`)
      else root.style.removeProperty(NAV_MEASURED_HEIGHT_PROPERTY)
    }
    const fit = () => {
      const style = getComputedStyle(row)
      const available =
        row.clientWidth - (parseFloat(style.paddingLeft) || 0) - (parseFloat(style.paddingRight) || 0)
      const copies = Array.from(measure.children).map((child) => child.getBoundingClientRect().width)
      const moreWidth = copies.pop() ?? 0
      const next = fitBottomNavItems({
        widths: copies,
        moreWidth,
        available,
        gap: parseFloat(style.columnGap) || 0,
        limit: countLimit,
      })
      setFitCount((current) => (current === next ? current : next))
    }
    const update = () => {
      publish()
      fit()
    }
    update()
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(update)
    observer?.observe(row)
    // The copies, not their zero-size container: a copy grows with its label.
    for (const copy of Array.from(measure.children)) observer?.observe(copy)
    return () => {
      observer?.disconnect()
      root.style.removeProperty(NAV_MEASURED_HEIGHT_PROPERTY)
    }
  }, [countLimit, itemsKey])

  // The open menu never runs above the screen: it may be as tall as the space between
  // the top of the viewport and the bar, and scrolls inside itself beyond that
  // (finding W2-R2-1: at 200% text the super admin's first row started above the
  // viewport and could not be reached).
  const [menuMaxHeight, setMenuMaxHeight] = React.useState<number | null>(null)
  React.useLayoutEffect(() => {
    if (!isMoreOpen) return undefined
    const nav = navRef.current
    if (!nav) return undefined
    const update = () => {
      const space = nav.getBoundingClientRect().top - MENU_GAP_PX - MENU_TOP_MARGIN_PX
      setMenuMaxHeight(space > 0 ? Math.floor(space) : null)
    }
    update()
    window.addEventListener('resize', update)
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(update)
    observer?.observe(nav)
    return () => {
      window.removeEventListener('resize', update)
      observer?.disconnect()
    }
  }, [isMoreOpen])

  const isItemActive = (item: BottomNavItem) =>
    item.activeMatchPaths?.some(path => isActiveRoute(path)) ?? isActiveRoute(item.href)

  const shownCount = Math.min(fitCount, countLimit)
  const primaryItems = visibleItems.slice(0, shownCount)
  const overflowItems = visibleItems.slice(shownCount)
  const shouldOverflow = overflowItems.length > 0
  const isMoreActive = overflowItems.some(isItemActive)

  return (
    <nav
      ref={navRef}
      className={cn(
        'fixed bottom-0 left-0 right-0 z-50',
        'border-t border-border/45 bg-background shadow-sm',
        'md:hidden',
        className
      )}
      style={{ paddingBottom: `max(8px, ${insets.bottom}px)` }}
      role="navigation"
      aria-label="Bottom navigation"
    >
      {/*
        The invisible copies the fit is measured on: every item in order, then More.
        Zero height and `visibility: hidden`, so they take no room, cannot be focused
        or hit, and are hidden from assistive technology.
      */}
      <div
        ref={measureRef}
        className="pointer-events-none invisible absolute left-0 top-0 flex h-0 w-0 overflow-hidden"
        aria-hidden="true"
      >
        {visibleItems.map((item) => (
          <BottomNavMeasureItem key={item.href} label={item.label} />
        ))}
        <BottomNavMeasureItem label="More" />
      </div>

      {isMoreOpen && shouldOverflow && (
        <>
          <div className="fixed inset-0 z-[-1]" onClick={() => setIsMoreOpen(false)} aria-hidden="true" />
          {/*
            The menu keeps to the space above the bar and scrolls inside itself
            (fixall F2.2, W2-R2-1). Its items are the bar's own items, wrapping
            onto as many rows as their whole labels need, so a label is never cut
            and nothing runs past the screen's edge.
          */}
          <div
            id="bottom-navigation-overflow"
            className="absolute bottom-full left-[12px] right-[12px] mb-[12px] overflow-y-auto overscroll-contain rounded-lg border border-border/60 bg-background p-[12px] shadow-lg"
            style={menuMaxHeight ? { maxHeight: `${menuMaxHeight}px` } : undefined}
            role="menu"
            aria-label="More navigation items"
            onKeyDown={(e) => {
              if (e.key === 'Escape') {
                setIsMoreOpen(false)
                moreButtonRef.current?.focus()
              }
            }}
          >
            <div className="mx-auto mb-2 h-1 w-12 rounded-full bg-muted" aria-hidden="true" />
            <div className="flex flex-wrap gap-[8px]">
              {overflowItems.map((item) => (
                <BottomNavLink
                  key={item.href}
                  item={item}
                  isActive={isItemActive(item)}
                  onNavigate={() => setIsMoreOpen(false)}
                  role="menuitem"
                />
              ))}
            </div>
          </div>
        </>
      )}

      <div ref={rowRef} className={NAV_ROW_CLASSES}>
        {primaryItems.map((item) => (
          <BottomNavLink key={item.href} item={item} isActive={isItemActive(item)} />
        ))}
        {shouldOverflow && (
          <button
            type="button"
            ref={moreButtonRef}
            onClick={() => setIsMoreOpen((prev) => !prev)}
            className={cn(
              'flex flex-col items-center justify-center rounded-lg',
              NAV_ITEM_SIZE_CLASSES,
              NAV_ITEM_PADDING_CLASSES,
              'touch-manipulation select-none [-webkit-tap-highlight-color:transparent]',
              'transition-colors duration-150',
              // Same token pair and reason as `BottomNavLink` above (GATE-13.3-12).
              isMoreActive || isMoreOpen
                ? `${ACTIVE_ITEM_TOKENS} font-semibold`
                : 'text-muted-foreground hover:bg-muted/50 hover:text-foreground'
            )}
            aria-expanded={isMoreOpen}
            aria-controls="bottom-navigation-overflow"
            aria-label="More navigation items"
          >
            <MoreHorizontal className={cn('h-5 w-5', isMoreActive || isMoreOpen ? 'text-accent-foreground' : 'text-muted-foreground')} aria-hidden="true" />
            <span aria-hidden="true" className={cn(NAV_LABEL_CLASSES, isMoreActive || isMoreOpen ? 'text-accent-foreground' : 'text-muted-foreground')}>
              More
            </span>
          </button>
        )}
      </div>
    </nav>
  )
}

/** Spacer component to prevent content from being hidden behind bottom nav */
export function BottomNavigationSpacer({ className }: { className?: string }) {
  const { insets } = useSafeArea()

  return (
    <div
      className={cn('md:hidden', className)}
      style={{ height: `calc(64px + max(8px, ${insets.bottom}px))` }}
      aria-hidden="true"
    />
  )
}
