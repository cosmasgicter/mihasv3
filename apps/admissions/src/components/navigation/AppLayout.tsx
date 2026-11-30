import React, { ReactNode } from 'react'
import '@/styles/admin-colors.css'
import { useLocation, useNavigate } from 'react-router-dom'
import { BottomNavigation } from '@/components/ui/BottomNavigation'
import { MobilePageHeader } from '@/components/ui/MobilePageHeader'
import { DesktopSidebar } from './DesktopSidebar'
import { Header, PLATFORM_SCOPE_LABEL } from './Header'
import { useAuth } from '@/contexts/AuthContext'
import { SidebarProvider, useSidebar } from '@/contexts/SidebarContext'
import { useResponsive } from '@/hooks/useResponsive'
import { useScrollRestoration } from '@/hooks/useScrollRestoration'
import { resolveBackAction } from './backNavigation'
import { SkipLink } from '@/components/ui/SkipLink'
import { NotificationBell } from '@/components/student/NotificationBell'
import { BuildVersionBadge } from '@/components/ui/BuildVersionBadge'
import { useSignOutAction } from '@/hooks/useSignOutAction'
import { useToastStore } from '@/hooks/useToast'
import { RouteTransition } from '@/components/smoothui/page-transition'
import { designTokens } from '@/design-system/tokens'
import { APP_MAIN_CONTENT_ID } from '@/lib/accessibility-utils'
import { cn } from '@/lib/utils'
import {
  LogOut,
  UserCircle2,
} from 'lucide-react'
import { toError } from '@/lib/toError'
import { useTenantNavItem } from './tenantNav'
import { useCapabilities } from '@/contexts/CapabilityContext'
import { filterAdminNavItems } from './adminNavAccess'
import { matchesRoutePath, navLabelFor, pathFor, routeByPath, routeById, studentNavRoutes, type ProductRouteDefinition } from '@/routes/routeRegistry'

interface AppLayoutProps {
  children: ReactNode
}

/** Map route paths to human-readable page titles for the mobile header */
const pageTitles: Record<string, string> = {
  [pathFor('student.dashboard')]: 'Dashboard',
  [pathFor('student.applicationWizard')]: 'Application',
  '/apply': 'Application',
  [pathFor('student.payment')]: 'Payment',
  [pathFor('student.interview')]: 'Interview',
  [pathFor('student.settings')]: 'Settings',
  // Task 10.1 (R13.8): the two are named apart. "Notifications" for the
  // preferences screen was half of why the inbox was hard to find.
  [pathFor('student.notifications')]: 'Notification settings',
  [pathFor('student.communications')]: 'Communications',
  [pathFor('student.status')]: 'Application status',
  [pathFor('admin.dashboard')]: 'Admin dashboard',
  [pathFor('admin.applications')]: 'Applications',
  [pathFor('admin.users')]: 'Users',
  [pathFor('admin.tenants')]: 'Tenants',
  [pathFor('admin.programs')]: 'Programs',
  [pathFor('admin.intakes')]: 'Intakes',
  [pathFor('admin.audit')]: 'Audit trail',
  [pathFor('admin.programFees')]: 'Programme fees',
  [pathFor('admin.settings')]: 'Settings',
}

/** Routes that should show a back button on mobile */
const backRoutes = new Set([
  pathFor('student.applicationWizard'),
  '/apply',
  pathFor('student.payment'),
  pathFor('student.interview'),
  pathFor('student.status'),
  pathFor('admin.applications'),
  pathFor('admin.users'),
  pathFor('admin.tenants'),
  pathFor('admin.programs'),
  pathFor('admin.intakes'),
  pathFor('admin.audit'),
  pathFor('admin.programFees'),
])

// The registry's `navLabel` is the one label: visible text and accessible name,
// on the bottom bar and in the sidebar alike (task 31.1, R21.1, R15.4).
const navItemFromRoute = (route: ProductRouteDefinition) => ({
  href: route.path,
  label: navLabelFor(route),
  icon: route.nav!.icon,
  activeMatchPaths: route.nav?.activeMatchPaths ?? [],
})

/** Admin bottom nav items. The tenant item (/admin/tenants) is injected at
 *  render time from the shared capability-gated helper (R13.4). */
const adminNavItems = [
  navItemFromRoute(routeById('admin.dashboard')),
  navItemFromRoute(routeById('admin.applications')),
  navItemFromRoute(routeById('admin.programs')),
  navItemFromRoute(routeById('admin.intakes')),
  navItemFromRoute(routeById('admin.users')),
  navItemFromRoute(routeById('admin.programFees')),
  navItemFromRoute(routeById('admin.audit')),
  navItemFromRoute(routeById('admin.settings')),
]

/**
 * Student navigation for the shell (desktop sidebar and the mobile drawer).
 *
 * Task 10.1 (R13.8, STU-14): the **inbox** is a navigation destination here, not
 * only on the mobile bottom bar. The (since-removed, never-rendered)
 * `MobileBottomNav` was corrected to point its primary tab at
 * `student.communications`, but this list still offered only
 * `student.notifications` — the preferences screen — under the label
 * "Notifications". So a desktop student had no way to reach the one
 * communications history from the shell, and the item that *looked* like the
 * inbox was settings. Navigation rules are identical on desktop and mobile, so
 * "one inbox, reachable" has to hold on both.
 *
 * Task 34.1 (D16 option A, R21.3): the list is read from the registry and holds
 * three destinations, "My application", "Messages" and "Account". The routes
 * they contain stay live and keep their destination highlighted through
 * `activeMatchPaths`.
 */
const studentNavItems = studentNavRoutes().map(navItemFromRoute)

const studentLogoutNavItem = { href: pathFor('auth.signIn'), label: 'Logout', icon: LogOut }

const AppLayoutContent = React.memo(function AppLayoutContent({ children }: AppLayoutProps) {
  const { user, isAdmin } = useAuth()
  const { signOut, isSigningOut } = useSignOutAction()
  const toast = useToastStore()
  const { collapsed } = useSidebar()
  const { isMobile } = useResponsive()
  const location = useLocation()
  const navigate = useNavigate()
  const tenantNavItem = useTenantNavItem()
  const caps = useCapabilities()

  // Apply scroll restoration to preserve positions across tab switches
  useScrollRestoration()

  if (!user) {
    return <>{children}</>
  }

  const collapsedWidth = designTokens.layout.sidebarCollapsed
  const expandedWidth = designTokens.layout.sidebarExpanded

  const resolvePageTitle = (pathname: string): string => {
    // The route registry's label names the page (task 31.3, R21.6); the map
    // below is the fallback for routes the registry gives no navigation label.
    const registryLabel = routeByPath(pathname)?.nav?.label
    if (registryLabel) return registryLabel
    const exactMatch = pageTitles[pathname]
    if (exactMatch) return exactMatch
    const nestedMatch = Object.entries(pageTitles).find(([path]) =>
      pathname.startsWith(`${path}/`)
    )?.[1]
    return nestedMatch || 'Beanola'
  }

  // Determine mobile header props from current route
  const pageTitle = resolvePageTitle(location.pathname)
  const showBack = backRoutes.has(location.pathname) || location.pathname.includes('/application/')
  // `/apply` is the wizard's alias, so it is a student route too: without it a
  // student's mobile header there had no profile, notification or log-out control
  // (fixall F2.5; the one still-relevant line of commit 34fdea8be).
  const isStudentRoute = location.pathname.startsWith('/student') || location.pathname === '/apply'
  const isWizardRoute = location.pathname === '/apply' || location.pathname.startsWith(pathFor('student.applicationWizard'))
  // The review page carries its own sticky decision bar; the bottom navigation
  // would sit over it (task 30.3, R17.3).
  const isAdminReviewRoute = matchesRoutePath(location.pathname, routeById('admin.applicationReview'))
  const handleBack = () => {
    const action = resolveBackAction({
      isWizardRoute,
      locationKey: location.key,
      historyIndex: (window.history.state as { idx?: number } | null)?.idx ?? null,
      dashboardPath: pathFor('student.dashboard'),
    })
    if (action.kind === 'path') navigate(action.path, { replace: true })
    else navigate(-1)
  }
  const handleSignOut = async () => {
    try {
      await signOut()
      toast.success('Signed out', 'You have been signed out successfully.')
    } catch (error) {
      const message = toError(error).message || 'Please try again.'
      toast.error('Sign out failed', message)
    }
  }

  /*
    The authenticated mobile header's controls, at 44 x 44 (GATE-13.3-01, 13.6
    §8.1 item L6; R16.2, finding STU-03).

    These were `h-10 w-10` — 40.000 x 40.000, measured by task 13.3 on **every**
    authenticated route, 86 times across 8 surfaces x 6 viewports x 2 device
    profiles, and the admin header rendered the same pattern. R16.2 is
    *"EVERY pointer target SHALL be at least 44 by 44 CSS pixels"*, so a control
    present on every route was 4 px short everywhere.

    `min-h-touch` / `min-w-touch` are the repo's own utilities for exactly this
    (`tailwind.config.js` → `minHeight.touch` / `minWidth.touch` = 44px). The
    glyph stays at `h-5 w-5`; only the hit area grew, so nothing about the header's
    look changes beyond 2 px of radius on each control.
  */
  const mobileActionClass =
    'inline-flex min-h-touch min-w-touch items-center justify-center rounded-full border border-border bg-card text-foreground transition-colors hover:bg-accent'

  const mobileActions = !isAdmin && isStudentRoute ? (
    <div className="flex items-center justify-end gap-1 pr-1">
      <button
        type="button"
        onClick={() => navigate(pathFor('student.settings'))}
        className={mobileActionClass}
        aria-label="Open profile settings"
      >
        <UserCircle2 className="h-5 w-5" />
      </button>
      <NotificationBell />
      <button
        type="button"
        onClick={() => { void handleSignOut() }}
        disabled={isSigningOut}
        className={cn(mobileActionClass, 'disabled:opacity-60')}
        aria-label="Log out"
        aria-busy={isSigningOut}
      >
        <LogOut className={cn('h-5 w-5', isSigningOut && 'opacity-60')} />
      </button>
    </div>
  ) : isAdmin ? (
    <div className="flex items-center justify-end gap-1 pr-1">
      <button
        type="button"
        onClick={() => { void handleSignOut() }}
        disabled={isSigningOut}
        className={cn(mobileActionClass, 'disabled:opacity-60')}
        aria-label="Sign out"
        aria-busy={isSigningOut}
      >
        <LogOut className={cn('h-5 w-5', isSigningOut && 'opacity-60')} />
      </button>
    </div>
  ) : undefined

  // Pick nav items based on role
  const resolvedAdminNavItems = (() => {
    const visibleItems = filterAdminNavItems(adminNavItems, caps)
    if (!tenantNavItem) return visibleItems
    const usersIndex = visibleItems.findIndex((item) => item.href === pathFor('admin.users'))
    const insertAt = usersIndex >= 0 ? usersIndex + 1 : visibleItems.length
    const items = [...visibleItems]
    items.splice(insertAt, 0, {
      href: tenantNavItem.to,
      label: tenantNavItem.label,
      icon: tenantNavItem.icon,
      activeMatchPaths: [],
    })
    return items
  })()

  const navItems = isAdmin
    ? [
      ...resolvedAdminNavItems,
      {
        ...studentLogoutNavItem,
        onClick: () => { void handleSignOut() },
        activeMatchPaths: [],
      },
    ]
    : [
      ...studentNavItems,
      {
        ...studentLogoutNavItem,
        onClick: () => { void handleSignOut() },
        activeMatchPaths: [],
      },
    ]

  return (
    <div className="flex min-h-screen w-full overflow-x-hidden bg-muted/30">
      <SkipLink href={`#${APP_MAIN_CONTENT_ID}`}>Skip to main content</SkipLink>
      <DesktopSidebar />

      <div className="flex flex-col flex-1 min-w-0">
        {/* Desktop header */}
        <Header />

        {/* Mobile page header — visible below md */}
        <MobilePageHeader
          title={pageTitle}
          showBack={showBack}
          onBack={handleBack}
          actions={mobileActions}
          scopeLabel={isAdmin && caps.isSuperAdmin ? PLATFORM_SCOPE_LABEL : undefined}
        />

        <main
          id={APP_MAIN_CONTENT_ID}
          tabIndex={-1}
          className={cn(
            'flex-1 scroll-smooth overflow-x-hidden transition-all duration-300 ease-in-out',
            isWizardRoute ? 'pb-6 md:pb-6' : 'pb-20 md:pb-6'
          )}
          style={{
            // The fixed mobile header's own height (fixall F2.3, `--mobile-header-offset`).
            paddingTop: isMobile ? 'var(--mobile-header-offset)' : 'var(--header-height)',
            marginLeft: isMobile ? 0 : (collapsed ? collapsedWidth : expandedWidth),
            width: isMobile ? '100%' : `calc(100% - ${collapsed ? collapsedWidth : expandedWidth}px)`,
          }}
        >
          <RouteTransition mode="fade">
            {children}
          </RouteTransition>
          {import.meta.env.DEV && (
            <div className="px-4 pb-4 pt-2 md:px-6">
              <BuildVersionBadge className="ml-auto w-fit" />
            </div>
          )}
        </main>
      </div>

      {/* Canonical bottom navigation — mobile only */}
      {!isWizardRoute && (
        isAdminReviewRoute ? null : (
          <BottomNavigation
            items={navItems}
            isAuthenticated
            overflowMode
          />
        )
      )}
    </div>
  )
})

export const AppLayout = React.memo(function AppLayout({ children }: AppLayoutProps) {
  return (
    <SidebarProvider>
      <AppLayoutContent>{children}</AppLayoutContent>
    </SidebarProvider>
  )
})
