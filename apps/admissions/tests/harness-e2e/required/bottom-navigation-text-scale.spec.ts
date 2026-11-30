/**
 * Required harness check: the bottom navigation keeps one row, every item whole and on
 * screen, and every destination reachable, when the text is enlarged
 * (platform-simplification task 22.5, Requirement 21.2; fixall F2.2, findings W2-R2-1
 * and W2-R2-2).
 *
 * History. The rendered design gate measures the bar at 390 x 844 with the default
 * text size only. Task 22.5's first fix made the row a grid that pushed items past the
 * right edge once the text was enlarged (W2-R1-1); its second fix wrapped the row
 * instead, which at 200% text stacked the student's bar three rows high (371 px) and
 * pushed the super admin's More menu above the top of short screens (W2-R2-1, W2-R2-2).
 * Decided 2026-11-30 under the owner's full approval: priority-plus. The bar keeps one
 * row and moves the items that do not fit into More, last item first; the More menu
 * keeps to the space above the bar and scrolls inside itself.
 *
 * Text is enlarged the way the repo's other R16.8 checks do it: the root element's
 * font size is set before first paint (`a11y-zoom-dimensions.spec.ts`, Dimension 6).
 * At 100%, 150% and 200% text, on 320x568, 360x640, 375x667, 390x844 and 412x915, for a
 * student, a tenant admin and a super admin, this asserts:
 *
 * 1. the bar is one row;
 * 2. the content window, between the bottom of the mobile header and the top of the
 *    bar, is at least half the viewport's height;
 * 3. every destination is reachable: the bar's items and the More menu's items are
 *    together exactly the role's destinations, in order;
 * 4. every label is whole (not cut, not spilling out of its item) and the item's
 *    accessible name contains it (WCAG 2.5.3);
 * 5. every item, in the bar and in the menu, is at least 44 x 44 px;
 * 6. nothing overflows horizontally: the page does not scroll sideways and every item
 *    ends inside the viewport;
 * 7. the open More menu lies inside the viewport above the bar, has a maximum height
 *    and scrolls inside itself, and each of its items can be scrolled into view there;
 * 8. scrolled to the end, the page's last content ends above the bar.
 *
 * The measurements are attached to each test as JSON. Runs with the strict harness
 * gates (`harness-fixtures.ts`) in both required projects.
 */
import { test, expect, type Page } from '../harness-fixtures';
import { SUPERADMIN_EMAIL, SUPERADMIN_PASSWORD } from '../helpers/api';
import {
  allowHarnessNoise,
  buildStudentWorld,
  loginStudent,
  settled,
  type StudentWorld,
} from '../helpers/surfaces-13-3';
import { createScopedTenantAdmin } from '../helpers/two-tenant';

const BOTTOM_NAV = 'nav[aria-label="Bottom navigation"]';

const VIEWPORTS = [
  { width: 320, height: 568 },
  { width: 360, height: 640 },
  { width: 375, height: 667 },
  { width: 390, height: 844 },
  { width: 412, height: 915 },
] as const;

/** 100% is the control. */
const TEXT_SIZES = [
  { label: '100', rootPx: 16 },
  { label: '150', rootPx: 24 },
  { label: '200', rootPx: 32 },
] as const;

interface Role {
  id: 'student' | 'tenantAdmin' | 'superAdmin';
  url: string;
  /**
   * Every destination of the role's bar, in order: the student's are D16's three and
   * Logout; the admins' come from the route registry filtered by capability
   * (`AppLayout.tsx`, `adminNavAccess.ts`), with the capability-driven tenant item
   * (`tenantNav.ts`) after Users: "My school" for this scoped tenant admin (review,
   * documents, payments, export and manage on one school), "Tenants" for the
   * platform operator.
   */
  destinations: string[];
  ready: (page: Page) => Promise<void>;
}

const ROLES: Role[] = [
  {
    id: 'student',
    url: '/student/dashboard',
    destinations: ['My application', 'Messages', 'Account', 'Logout'],
    ready: async (page) => {
      await expect(page.getByTestId('student-next-action')).toBeVisible({ timeout: 45_000 });
    },
  },
  {
    id: 'tenantAdmin',
    url: '/admin/applications',
    destinations: ['Home', 'Apps', 'Users', 'My school', 'Logout'],
    ready: async (page) => {
      await expect(page.locator('main').first()).toBeVisible({ timeout: 45_000 });
    },
  },
  {
    id: 'superAdmin',
    url: '/admin/applications',
    destinations: ['Home', 'Apps', 'Courses', 'Intakes', 'Users', 'Tenants', 'Fees', 'Audit', 'Settings', 'Logout'],
    ready: async (page) => {
      await expect(page.locator('main').first()).toBeVisible({ timeout: 45_000 });
    },
  },
];

interface ItemBox {
  name: string;
  label: string;
  left: number;
  right: number;
  top: number;
  bottom: number;
  width: number;
  height: number;
  labelLeft: number | null;
  labelRight: number | null;
  labelScrollWidth: number;
  labelClientWidth: number;
}

interface NavMeasurement {
  rootFontSize: string;
  viewport: { width: number; height: number };
  scrollWidth: number;
  items: ItemBox[];
  /** Every destination in order, from the bar's invisible measuring copies; null without them. */
  allDestinations: string[] | null;
  rows: number;
  navTop: number;
  navHeight: number;
  headerBottom: number;
  measuredHeightProperty: string;
  bottomOffsetProperty: string;
}

interface MenuMeasurement {
  present: boolean;
  top: number;
  bottom: number;
  left: number;
  right: number;
  maxHeight: string;
  overflowY: string;
  scrollHeight: number;
  clientHeight: number;
  items: ItemBox[];
  /** Each item, scrolled into view inside the menu: whether it then lies inside the menu's box. */
  reachable: Array<{ label: string; inside: boolean }>;
}

interface ReachMeasurement {
  scrolledTo: number;
  navTop: number;
  lowestContentBottom: number;
  lowestContent: string;
}

let world: StudentWorld | undefined;
let tenantAdmin: { email: string; password: string } | undefined;

test.beforeAll(async () => {
  world = await buildStudentWorld('navtext');
  tenantAdmin = await createScopedTenantAdmin(world.admin, world.institutionId, 'navtext');
});

test.afterAll(async () => {
  if (world) {
    await world.admin.ctx.dispose();
    world = undefined;
  }
});

async function signIn(page: Page, role: Role): Promise<void> {
  if (role.id === 'student') {
    await loginStudent(page, world!);
    return;
  }
  const credentials =
    role.id === 'tenantAdmin' ? tenantAdmin! : { email: SUPERADMIN_EMAIL, password: SUPERADMIN_PASSWORD };
  const login = await page.request.post('/api/v1/auth/login/', { data: credentials });
  expect(login.ok(), `${credentials.email} should log in (got ${login.status()})`).toBeTruthy();
}

/**
 * Define, in the page, the measurement of one container's controls (the bar's row,
 * or the open menu's list), as `window.__navItems`. An init script, so it runs before
 * the app and outside the page's content security policy.
 */
async function installItemMeasure(page: Page): Promise<void> {
  await page.addInitScript(() => {
    (window as unknown as { __navItems: (container: Element, selector?: string) => unknown[] }).__navItems = (
      container,
      selector = ':scope > a, :scope > button',
    ) =>
      Array.from(container.querySelectorAll<HTMLElement>(selector)).map((el) => {
        const r = el.getBoundingClientRect();
        const span = el.querySelector<HTMLElement>('span[aria-hidden="true"]:not([data-text-role])');
        let labelLeft: number | null = null;
        let labelRight: number | null = null;
        if (span) {
          const range = document.createRange();
          range.selectNodeContents(span);
          const t = range.getBoundingClientRect();
          labelLeft = t.left;
          labelRight = t.right;
        }
        return {
          name: el.getAttribute('aria-label') ?? '',
          label: (span?.textContent ?? '').trim(),
          left: r.left,
          right: r.right,
          top: r.top,
          bottom: r.bottom,
          width: r.width,
          height: r.height,
          labelLeft,
          labelRight,
          labelScrollWidth: span?.scrollWidth ?? 0,
          labelClientWidth: span?.clientWidth ?? 0,
        };
      });
  });
}

async function measureNav(page: Page): Promise<NavMeasurement> {
  return page.evaluate(
    ({ selector }) => {
      const items = (window as unknown as { __navItems: (container: Element, selector?: string) => ItemBox[] }).__navItems;
      const nav = document.querySelector<HTMLElement>(selector);
      if (!nav) throw new Error(`${selector} is not on the page`);
      const row = nav.lastElementChild as HTMLElement;
      const copies = nav.firstElementChild as HTMLElement;
      const rowItems = items(row);
      const tops = new Set(rowItems.map((item) => Math.round(item.top)));
      const root = document.documentElement;
      const navRect = nav.getBoundingClientRect();
      // The mobile page header: the fixed header that is rendered (the desktop one is
      // `display: none` below `md`).
      const header = Array.from(document.querySelectorAll<HTMLElement>('header')).find(
        (el) => getComputedStyle(el).position === 'fixed' && el.getBoundingClientRect().height > 0,
      );
      return {
        rootFontSize: getComputedStyle(root).fontSize,
        viewport: { width: root.clientWidth, height: window.innerHeight },
        scrollWidth: root.scrollWidth,
        items: rowItems,
        // The bar's invisible measuring copies (fixall F2.2), when the bar has them.
        allDestinations:
          copies && copies !== row && copies.getAttribute('aria-hidden') === 'true'
            ? Array.from(copies.children)
                .map((copy) => (copy.getAttribute('data-label') ?? '').trim())
                .slice(0, -1)
            : null,
        rows: tops.size,
        navTop: navRect.top,
        navHeight: navRect.height,
        headerBottom: header ? header.getBoundingClientRect().bottom : 0,
        measuredHeightProperty: root.style.getPropertyValue('--bottom-nav-measured-height'),
        bottomOffsetProperty: getComputedStyle(root).getPropertyValue('--bottom-nav-safe-offset').trim(),
      };
    },
    { selector: BOTTOM_NAV },
  );
}

async function measureMenu(page: Page): Promise<MenuMeasurement> {
  return page.evaluate(async () => {
      const items = (window as unknown as { __navItems: (container: Element, selector?: string) => ItemBox[] }).__navItems;
      const menu = document.querySelector<HTMLElement>('#bottom-navigation-overflow');
      if (!menu) {
        return {
          present: false, top: 0, bottom: 0, left: 0, right: 0, maxHeight: '', overflowY: '',
          scrollHeight: 0, clientHeight: 0, items: [], reachable: [],
        };
      }
      const style = getComputedStyle(menu);
      const box = menu.getBoundingClientRect();
      menu.scrollTop = 0;
      const measured = items(menu, '[role="menuitem"]');
      const reachable: Array<{ label: string; inside: boolean }> = [];
      for (const el of Array.from(menu.querySelectorAll<HTMLElement>('[role="menuitem"]'))) {
        el.scrollIntoView({ block: 'nearest', inline: 'nearest' });
        await new Promise((resolve) => requestAnimationFrame(() => resolve(null)));
        const r = el.getBoundingClientRect();
        const m = menu.getBoundingClientRect();
        reachable.push({
          label: el.getAttribute('aria-label') ?? '',
          inside: r.top >= m.top - 0.5 && r.bottom <= m.bottom + 0.5 && r.left >= m.left - 0.5 && r.right <= m.right + 0.5,
        });
      }
      menu.scrollTop = 0;
      return {
        present: true,
        top: box.top,
        bottom: box.bottom,
        left: box.left,
        right: box.right,
        maxHeight: style.maxHeight,
        overflowY: style.overflowY,
        scrollHeight: menu.scrollHeight,
        clientHeight: menu.clientHeight,
        items: measured,
        reachable,
      };
  });
}

/**
 * Scroll to the end and find the lowest piece of content a student reads or uses
 * inside `main`: an element with its own text, or a control. Fixed and sticky
 * surfaces are skipped, and so are wrappers, whose boxes include the padding that
 * reserves the bar. Content clipped by an inner scroller counts only down to that
 * scroller's edge.
 */
async function measureReach(page: Page): Promise<ReachMeasurement> {
  return page.evaluate(async (selector) => {
    // `html` scrolls smoothly (`index.css`); jump instead, then let two frames land.
    window.scrollTo({ top: document.documentElement.scrollHeight, behavior: 'instant' as ScrollBehavior });
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve(null))));
    const nav = document.querySelector<HTMLElement>(selector)!;
    const main = document.querySelector('main')!;
    /** The element's visible bottom, or null when a fixed or sticky ancestor carries it. */
    const visibleBottom = (el: Element, bottom: number): number | null => {
      let clamped = bottom;
      for (let node: Element | null = el; node && node !== main; node = node.parentElement) {
        const style = getComputedStyle(node);
        if (style.position === 'fixed' || style.position === 'sticky') return null;
        if (node !== el && style.overflowY !== 'visible') {
          clamped = Math.min(clamped, node.getBoundingClientRect().bottom);
        }
      }
      return clamped;
    };
    let lowestContentBottom = Number.NEGATIVE_INFINITY;
    let lowestContent = '';
    for (const el of Array.from(main.querySelectorAll<HTMLElement>('*'))) {
      const ownText = Array.from(el.childNodes).some(
        (node) => node.nodeType === Node.TEXT_NODE && (node.textContent ?? '').trim() !== '',
      );
      const control = el.matches('a[href], button, input, select, textarea, [role="button"]');
      if (!ownText && !control) continue;
      const rect = el.getBoundingClientRect();
      if (rect.width <= 1 || rect.height <= 1) continue;
      const style = getComputedStyle(el);
      if (style.visibility === 'hidden' || style.display === 'none' || style.opacity === '0') continue;
      const bottom = visibleBottom(el, rect.bottom);
      if (bottom === null || bottom <= rect.top) continue;
      if (bottom > lowestContentBottom) {
        lowestContentBottom = bottom;
        lowestContent = `${el.tagName.toLowerCase()} "${(el.textContent ?? '').trim().replace(/\s+/g, ' ').slice(0, 60)}"`;
      }
    }
    return {
      scrolledTo: window.scrollY,
      navTop: nav.getBoundingClientRect().top,
      lowestContentBottom,
      lowestContent,
    };
  }, BOTTOM_NAV);
}

function overlap(a: ItemBox, b: ItemBox): number {
  const x = Math.min(a.right, b.right) - Math.max(a.left, b.left);
  const y = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
  return x > 0 && y > 0 ? x * y : 0;
}

function expectItemWhole(item: ItemBox, vw: number, vh: number, where: string): void {
  const at = `${where} "${item.label}" [${item.left.toFixed(1)}, ${item.right.toFixed(1)}] x [${item.top.toFixed(1)}, ${item.bottom.toFixed(1)}] in ${vw}x${vh}`;
  expect.soft(item.left, `${at} starts inside the viewport`).toBeGreaterThanOrEqual(-0.5);
  expect.soft(item.right, `${at} ends inside the viewport`).toBeLessThanOrEqual(vw + 0.5);
  expect.soft(item.width, `${at} is at least 44 px wide`).toBeGreaterThanOrEqual(43.5);
  expect.soft(item.height, `${at} is at least 44 px tall`).toBeGreaterThanOrEqual(43.5);
  expect.soft(item.label.length, `${at} shows its label`).toBeGreaterThan(0);
  expect.soft(item.name.toLowerCase(), `${at}: the accessible name contains the visible label`).toContain(
    item.label.toLowerCase(),
  );
  expect.soft(item.labelLeft!, `${at}: the label starts inside its item`).toBeGreaterThanOrEqual(item.left - 0.5);
  expect.soft(item.labelRight!, `${at}: the label ends inside its item`).toBeLessThanOrEqual(item.right + 0.5);
  expect.soft(item.labelScrollWidth, `${at}: the label is not cut`).toBeLessThanOrEqual(item.labelClientWidth + 0.5);
}

for (const role of ROLES) {
  for (const viewport of VIEWPORTS) {
    for (const size of TEXT_SIZES) {
      test(`${role.id}: the bottom navigation keeps one row, whole labels and every destination at ${size.label}% text, ${viewport.width}x${viewport.height}`, async ({
        page,
        gate,
      }, testInfo) => {
        allowHarnessNoise(gate);
        await signIn(page, role);
        await page.setViewportSize(viewport);
        await installItemMeasure(page);
        // Before first paint, and again once the document exists (a11y-zoom-dimensions
        // measured the one-liner throwing before `documentElement` is there).
        await page.addInitScript((px) => {
          const apply = () => {
            document.documentElement?.style.setProperty('font-size', `${px}px`);
          };
          apply();
          document.addEventListener('DOMContentLoaded', apply, { once: true });
        }, size.rootPx);

        await page.goto(role.url, { waitUntil: 'domcontentloaded' });
        await settled(page);
        await role.ready(page);
        await expect(page.locator(BOTTOM_NAV)).toBeVisible({ timeout: 30_000 });
        // Let the bar's ResizeObserver settle after the last layout change.
        await page.waitForTimeout(400);

        const nav = await measureNav(page);
        const more = page.locator(`${BOTTOM_NAV} button[aria-label="More navigation items"]`);
        const hasMore = (await more.count()) > 0;
        let menu: MenuMeasurement | null = null;
        if (hasMore) {
          await more.click();
          await expect(page.locator('#bottom-navigation-overflow')).toBeVisible();
          await page.waitForTimeout(150);
          menu = await measureMenu(page);
          // More toggles its menu.
          await more.click();
          await expect(page.locator('#bottom-navigation-overflow')).toHaveCount(0);
        }
        const reach = await measureReach(page);
        await testInfo.attach(`bottom-nav-${role.id}-${viewport.width}x${viewport.height}-${size.label}.json`, {
          body: JSON.stringify({ role: role.id, size: size.label, nav, menu, reach }, null, 2),
          contentType: 'application/json',
        });
        const windowHeight = nav.navTop - nav.headerBottom;
        console.log(
          `[nav-text-scale] ${testInfo.project.name} ${role.id} ${viewport.width}x${viewport.height} ${size.label}%: ` +
            `rows=${nav.rows} bar=[${nav.items.map((i) => i.label).join('|')}] ` +
            `menu=[${(menu?.items ?? []).map((i) => i.label).join('|')}] navHeight=${nav.navHeight.toFixed(1)} ` +
            `headerBottom=${nav.headerBottom.toFixed(1)} window=${windowHeight.toFixed(1)}/${nav.viewport.height} ` +
            `menuTop=${menu ? menu.top.toFixed(1) : '-'} menuMax=${menu?.maxHeight ?? '-'} ` +
            `scrollWidth=${nav.scrollWidth}`,
        );

        expect(nav.rootFontSize, 'the enlarged root font is applied').toBe(`${size.rootPx}px`);
        const { width: vw, height: vh } = nav.viewport;
        // Each criterion is a soft assertion, so a failing run reports all of them.

        // 1. One row.
        expect.soft(nav.rows, 'the bar is one row').toBe(1);

        // 2. The content window.
        expect
          .soft(windowHeight, `the content window (${windowHeight.toFixed(1)} px) is at least half of ${vh} px`)
          .toBeGreaterThanOrEqual(vh / 2 - 0.5);

        // 3. Every destination is reachable, in order: the bar's items, then the menu's.
        const barLabels = nav.items.filter((item) => item.name !== 'More navigation items').map((item) => item.label);
        const menuLabels = (menu?.items ?? []).map((item) => item.label);
        expect
          .soft([...barLabels, ...menuLabels], `the bar and the More menu hold the ${role.id}'s destinations once, in order`)
          .toEqual(role.destinations);
        expect.soft(nav.allDestinations, "the bar's measuring copies name the same destinations").toEqual(role.destinations);
        expect
          .soft(hasMore, 'More appears exactly when a destination is not on the bar')
          .toBe(barLabels.length < role.destinations.length);

        // 4 and 5. Whole labels, accessible names and 44 px targets, in the bar.
        for (const item of nav.items) {
          expectItemWhole(item, vw, vh, 'bar item');
          expect.soft(item.top, `bar item "${item.label}" is below the top of the viewport`).toBeGreaterThanOrEqual(-0.5);
          expect.soft(item.bottom, `bar item "${item.label}" ends above the bottom of the viewport`).toBeLessThanOrEqual(vh + 0.5);
        }
        nav.items.forEach((a, i) => {
          for (const b of nav.items.slice(i + 1)) {
            expect.soft(overlap(a, b), `"${a.label}" and "${b.label}" do not overlap`).toBeLessThanOrEqual(0.5);
          }
        });

        // 6. Nothing overflows horizontally.
        expect.soft(nav.scrollWidth, 'the page does not scroll sideways').toBeLessThanOrEqual(vw + 0.5);

        // 7. The open menu: inside the viewport, above the bar, bounded, scrolling inside itself.
        if (menu) {
          expect.soft(menu.present, 'More opens its menu').toBe(true);
          expect.soft(menu.top, 'the menu starts inside the viewport').toBeGreaterThanOrEqual(-0.5);
          expect.soft(menu.bottom, 'the menu ends above the bar').toBeLessThanOrEqual(nav.navTop + 0.5);
          expect.soft(menu.left, 'the menu starts inside the viewport').toBeGreaterThanOrEqual(-0.5);
          expect.soft(menu.right, 'the menu ends inside the viewport').toBeLessThanOrEqual(vw + 0.5);
          expect.soft(menu.maxHeight, 'the menu has a maximum height').not.toBe('none');
          expect.soft(['auto', 'scroll'], 'the menu scrolls inside itself').toContain(menu.overflowY);
          for (const item of menu.items) {
            expectItemWhole(item, vw, vh, 'menu item');
          }
          for (const entry of menu.reachable) {
            expect.soft(entry.inside, `menu item "${entry.label}" can be scrolled into view inside the menu`).toBe(true);
          }
        }

        // 8. Nothing is left underneath the bar.
        expect
          .soft(
            reach.lowestContentBottom,
            `scrolled to the end, the page's last content (${reach.lowestContent}) ends above the bar's top edge`,
          )
          .toBeLessThanOrEqual(reach.navTop + 0.5);
      });
    }
  }
}
