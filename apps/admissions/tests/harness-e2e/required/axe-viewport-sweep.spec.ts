/**
 * Required V2 harness — **axe WCAG A/AA across all six R16.7 viewports**
 * (admissions-v2 task **13.3**).
 *
 * Spec:         `.kiro/specs/admissions-v2-canonical-rebuild/` phase 13, third
 *               bullet. Requirements: **R16.2** (WCAG 2.1 AA), **R18.3**
 *               (frontend accessibility tests are part of the gate).
 * Findings:     **STU-03**, **STU-04**, **STU-05**, **STU-14**, **STU-20**,
 *               **STU-23**, **STU-24**.
 *
 * ## Why this is a separate file with one test per viewport
 *
 * This is the part of the task that is designed around a **measurement**, not a
 * preference. 13.1 §6.1 recorded six runs of `design-system-defluff.spec.ts:664`
 * — the existing axe sweep — and the account is unambiguous:
 *
 * | run | result |
 * |---|---|
 * | full profile, desktop x2 | 13.1 s, 13.0 s |
 * | full profile, mobile, run 1 | 19.1 s |
 * | full profile, mobile, run 2 | **timeout at 31.1 s** |
 * | alone, on a used stack | **timeout at 38.3 s** |
 * | alone, on a freshly seeded stack | 17.5 s |
 *
 * **No axe violation in any of the six.** Every failure was `Test timeout of
 * 30000ms exceeded`, because that test walks four routes at two widths inside one
 * 30 s test-level budget. This task scans across **six** widths, so repeating that
 * shape would guarantee the same result and then invite it to be misread.
 *
 * So: **one test per viewport**, each with the profile's own generous per-test
 * budget, and the per-surface scan duration recorded next to each result. A slow
 * navigation therefore costs one row of six rather than the whole sweep, and —
 * the point — a timeout is legible as a **duration** finding rather than an
 * accessibility one. The two are never allowed to look alike: this file records
 * `scanMs` per surface, so a row that fails on time carries the number that says
 * so.
 *
 * ## What is scanned
 *
 * Five surfaces, chosen as one per finding rather than as a sample: the public
 * tracker (STU-24), the dashboard (STU-04), the wizard (STU-03), the canonical
 * application workspace (STU-23) and settings (STU-20). `/student/payment` and
 * `/student/notifications` are covered by the pixel matrix and the aria-snapshot
 * journey; adding them here would spend budget on the axis this file is explicitly
 * conserving, and §the evidence file states the boundary rather than implying
 * coverage.
 *
 * Critical and serious violations fail. Moderate and minor are **recorded** in the
 * evidence rather than dropped, which is 11.5's convention and the honest one: a
 * report that says "zero violations" when it means "zero blocking violations" is
 * the kind of claim this spec exists to stop.
 */
import { mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import AxeBuilder from '@axe-core/playwright';
import { test, expect, type Page } from '../harness-fixtures';
import {
  allowHarnessNoise,
  attributedAxeViolation,
  buildStudentWorld,
  evidenceRoot,
  loginStudent,
  recordRow,
  settled,
  VIEWPORTS,
  type StudentWorld,
} from '../helpers/surfaces-13-3';

// Task 13.6 remediation L5-L6: see `evidenceRoot()` and GATE-13.1-07.
const RAW_ROOT = join(evidenceRoot(), 'raw');

interface AxeSurface {
  id: string;
  url: (world: StudentWorld) => string;
  auth: 'public' | 'student';
  finding: string;
  ready: (page: Page) => Promise<void>;
}

const AXE_SURFACES: AxeSurface[] = [
  {
    id: '/track-application',
    url: () => '/track-application',
    auth: 'public',
    finding: 'STU-24',
    ready: async (page) => {
      await expect(page.getByRole('heading', { name: /Track (your )?application/i }).first()).toBeVisible({
        timeout: 45_000,
      });
    },
  },
  {
    id: '/student/dashboard',
    url: () => '/student/dashboard',
    auth: 'student',
    finding: 'STU-04',
    ready: async (page) => {
      await expect(page.getByTestId('student-next-action')).toBeVisible({ timeout: 45_000 });
    },
  },
  {
    id: '/student/application-wizard',
    url: (world) => `/student/application-wizard?mode=resume&draftId=${world.draftApplicationId}`,
    auth: 'student',
    finding: 'STU-03',
    ready: async (page) => {
      await expect(page.getByTestId('wizard-action-bar')).toBeVisible({ timeout: 60_000 });
    },
  },
  {
    id: '/student/status',
    url: () => '/student/status',
    auth: 'student',
    finding: 'STU-23',
    ready: async (page) => {
      await expect(page.locator('main').first()).toBeVisible({ timeout: 45_000 });
    },
  },
  {
    id: '/student/settings',
    url: () => '/student/settings',
    auth: 'student',
    finding: 'STU-20',
    ready: async (page) => {
      await expect(page.locator('main').first()).toBeVisible({ timeout: 45_000 });
    },
  },
];

/*
  Deliberately NOT `mode: 'serial'`: a finding at one width must not stop the other
  five from being scanned. Each viewport is already its own test with its own budget
  — that slicing is this file's whole reason for existing (13.1 §6.1).
*/

let world: StudentWorld | undefined;

test.beforeAll(async () => {
  mkdirSync(RAW_ROOT, { recursive: true });
  world = await buildStudentWorld('axe');
});

test.afterAll(async () => {
  if (world) {
    await world.admin.ctx.dispose();
    world = undefined;
  }
});

/**
 * Wait until nothing on the page is part-way through a fade (platform-simplification
 * task 22.5).
 *
 * axe computes contrast from the painted colour, opacity included, so text caught
 * mid-fade fails `color-contrast` although it passes at rest. The wizard's auto-save
 * confirmation does exactly that: "Saved" (`AutoSaveIndicator.tsx`,
 * `transition-opacity duration-slow`) shows for 3 s after the draft loads and then
 * fades out over 300 ms. Measured in the CI browser, the fade ran from about 2.6 s to
 * 2.9 s after the wizard's action bar appeared, inside the scan, so this sweep failed
 * at whichever width the scan happened to overlap it (1280x800, 768x1024, 390x844 in
 * different runs) with `[serious] color-contrast @ .duration-slow`.
 *
 * So the scan starts once no finite CSS transition or animation is running and every
 * "Saved" confirmation has finished fading. The confirmation is then hidden, and the
 * whole page is scanned as before; nothing is excluded. The label itself is measured
 * at rest by the reduced-motion test below.
 */
async function waitForFadesToFinish(page: Page): Promise<void> {
  await page.waitForFunction(
    () => {
      const fading = document.getAnimations().some((animation) => {
        if (animation.playState !== 'running') return false;
        return animation.effect?.getComputedTiming().iterations !== Infinity;
      });
      if (fading) return false;
      const confirmations = Array.from(document.querySelectorAll('[role="status"] span')).filter(
        (el) => (el.textContent || '').trim() === 'Saved',
      );
      return confirmations.every((el) => getComputedStyle(el).opacity === '0');
    },
    undefined,
    { timeout: 20_000, polling: 100 },
  );
}

async function scan(
  page: Page,
  surface: AxeSurface,
  viewport: (typeof VIEWPORTS)[number],
  project: string,
  violations: string[],
): Promise<void> {
  await page.setViewportSize({ width: viewport.width, height: viewport.height });
  const navStarted = Date.now();
  await page.goto(surface.url(world!), { waitUntil: 'domcontentloaded' });
  await settled(page);
  await surface.ready(page);
  const navMs = Date.now() - navStarted;
  const settleStarted = Date.now();
  await waitForFadesToFinish(page);
  const settleMs = Date.now() - settleStarted;

  const axeStarted = Date.now();
  const results = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
    .analyze();
  const axeMs = Date.now() - axeStarted;

  const blocking = results.violations.filter(
    (v) => v.impact === 'critical' || v.impact === 'serious',
  );
  const nonBlocking = results.violations.filter(
    (v) => v.impact === 'moderate' || v.impact === 'minor',
  );

  recordRow(project, {
    kind: 'axe',
    project,
    viewport: viewport.label,
    surface: surface.id,
    finding: surface.finding,
    // The durations, separately, so a slow row is attributable.
    navMs,
    settleMs,
    axeMs,
    scanMs: navMs + axeMs,
    passes: results.passes.length,
    incomplete: results.incomplete.length,
    blocking: blocking.map((v) => ({
      id: v.id,
      impact: v.impact,
      help: v.help,
      finding: attributedAxeViolation(viewport.label, surface.id, v.id)?.finding ?? 'UNATTRIBUTED',
      nodes: v.nodes.map((n) => n.target.join(' ')).slice(0, 4),
    })),
    nonBlocking: nonBlocking.map((v) => ({
      id: v.id,
      impact: v.impact,
      help: v.help,
      nodeCount: v.nodes.length,
    })),
  });

  /*
    Violations are **collected** across the whole viewport's sweep, and GATE-13.3-11
    is allow-listed by (viewport, surface, rule) so the remaining surfaces still get
    scanned. Every violation is published in the ledger either way, with its
    `finding` field set to the id or to `UNATTRIBUTED`.

    The durations are recorded next to the result on purpose. 13.1 §6.1's whole point
    is that a timeout and an accessibility violation must never be mistaken for each
    other, so every row carries `navMs`, `axeMs` and the number of checks that
    passed — a row that fails on time says so in numbers.
  */
  for (const v of blocking) {
    if (attributedAxeViolation(viewport.label, surface.id, v.id)) continue;
    violations.push(
      `${surface.id} @ ${viewport.label}: [${v.impact}] ${v.id} — ${v.help} @ ` +
        `${v.nodes.map((n) => n.target.join(' ')).join(' | ')} ` +
        `(nav ${navMs} ms, axe ${axeMs} ms, ${results.passes.length} checks passed)`,
    );
  }
}

for (const viewport of VIEWPORTS) {
  test(`axe WCAG A/AA reports no blocking violation at ${viewport.label}`, async ({
    page,
    gate,
  }, testInfo) => {
    allowHarnessNoise(gate);
    const project = testInfo.project.name;
    const violations: string[] = [];
    for (const surface of AXE_SURFACES.filter((s) => s.auth === 'public')) {
      await scan(page, surface, viewport, project, violations);
    }
    await loginStudent(page, world!);
    for (const surface of AXE_SURFACES.filter((s) => s.auth === 'student')) {
      await scan(page, surface, viewport, project, violations);
    }
    expect(
      violations,
      `${AXE_SURFACES.length} surfaces scanned at ${viewport.label}; ` +
        `${violations.length} unattributed blocking violation(s)`,
    ).toEqual([]);
  });
}

// ---------------------------------------------------------------------------
// The auto-save confirmation, measured at rest (platform-simplification task 22.5)
// ---------------------------------------------------------------------------
/**
 * `scan()` waits until "Saved" has faded before axe runs, so the sweep above always
 * scans the wizard after the label is hidden and never measures the label itself
 * (W2 review, finding W2-R1-4). This keeps one measurement of it at rest.
 *
 * With reduced motion emulated the label has no fade: `index.css` sets every
 * transition to 0.01 ms, so "Saved" is fully opaque from the moment it appears until
 * its 3 s timer hides it. axe's `color-contrast` rule runs on the action bar's status
 * region inside that window. The label must be opaque before and after the scan, and
 * axe must have evaluated it, so the check cannot pass on a hidden label.
 *
 * The window starts at a save this test makes (fixall F4-R1-5). It used to be the
 * "Saved" the wizard shows when the draft loads, whose start the test cannot see:
 * `toHaveCSS` could find the label anywhere in its 3 s, and the scan then had only
 * what was left, so on a slow run the label hid during the scan (opacity "0" after
 * it; the scan itself had measured the label at rest). Now the test edits an optional
 * field, waits until that edit has taken the old label away, starts watching for the
 * new one on every animation frame, and presses "Save now": the scan begins within a
 * frame of the window opening and has the whole 3 s. `windowUsedMs` records how much
 * of it the scan took.
 */
test('the auto-save confirmation meets AA contrast at rest (reduced motion)', async ({
  page,
  gate,
}, testInfo) => {
  allowHarnessNoise(gate);
  const project = testInfo.project.name;
  await loginStudent(page, world!);
  await page.emulateMedia({ reducedMotion: 'reduce' });
  for (const viewport of VIEWPORTS.filter((v) => v.label === '390x844' || v.label === '1280x800')) {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    // The personal step, for an optional field this test can change (`?step=` is
    // honoured on a first load, task 11.2; this draft's school is assigned).
    await page.goto(`/student/application-wizard?mode=resume&draftId=${world!.draftApplicationId}&step=personal`, {
      waitUntil: 'domcontentloaded',
    });
    await settled(page);
    const bar = page.getByTestId('wizard-action-bar');
    await expect(bar).toBeVisible({ timeout: 60_000 });
    const saved = bar.locator('[role="status"] > span').filter({ hasText: 'Saved' });
    const nextOfKin = page.getByRole('textbox', { name: /^Next of kin name\b/ });
    await expect(nextOfKin).toBeEditable({ timeout: 30_000 });
    // An edit makes the draft dirty, so whichever "Saved" was showing goes away.
    await nextOfKin.fill(`Harness Kin ${viewport.label}`);
    await expect(saved, `the edit at ${viewport.label} takes the previous "Saved" away`).toHaveCount(0, {
      timeout: 15_000,
    });
    // From here a "Saved" at full opacity can only be the save this test makes.
    const shown = page.waitForFunction(
      () => {
        const label = Array.from(
          document.querySelectorAll('[data-testid="wizard-action-bar"] [role="status"] > span'),
        ).find((el) => (el.textContent || '').trim() === 'Saved');
        return label && getComputedStyle(label).opacity === '1' ? performance.now() : null;
      },
      undefined,
      { polling: 'raf', timeout: 30_000 },
    );
    await bar.getByRole('button', { name: 'Save now' }).click();
    const shownAt = Number(await (await shown).jsonValue());
    await expect(saved, `"Saved" is shown at rest at ${viewport.label}`).toHaveCSS('opacity', '1', {
      timeout: 15_000,
    });

    const results = await new AxeBuilder({ page })
      .include('[data-testid="wizard-action-bar"] [role="status"]')
      .withRules(['color-contrast'])
      .analyze();
    const { opacityAfter, scanEndedAt } = await saved.evaluate((el) => ({
      opacityAfter: getComputedStyle(el).opacity,
      scanEndedAt: performance.now(),
    }));
    // The node is found by its selector: axe truncates `html`, and the label's icon
    // path comes before its text.
    const measured: { target: string; data: unknown }[] = [];
    for (const node of results.passes.find((rule) => rule.id === 'color-contrast')?.nodes ?? []) {
      const target = String(node.target[0]);
      const text = await page.evaluate((selector) => document.querySelector(selector)?.textContent?.trim() ?? '', target);
      if (text !== 'Saved') continue;
      measured.push({ target, data: node.any.find((check) => check.id === 'color-contrast')?.data ?? null });
    }

    recordRow(project, {
      kind: 'axe-at-rest',
      project,
      viewport: viewport.label,
      surface: '/student/application-wizard',
      element: 'AutoSaveIndicator "Saved" (reduced motion)',
      opacityAfterScan: opacityAfter,
      // From the frame the label became opaque to the end of the scan, of its 3000 ms.
      windowUsedMs: Math.round(scanEndedAt - shownAt),
      measured,
      violations: results.violations.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.length })),
    });

    expect(opacityAfter, `the scan at ${viewport.label} ran while "Saved" was still at rest`).toBe('1');
    expect(
      measured.length,
      `axe evaluated the "Saved" label at ${viewport.label}: ${JSON.stringify(results.passes.map((r) => r.id))}`,
    ).toBeGreaterThan(0);
    expect(
      results.violations.map((v) => `[${v.impact}] ${v.id} @ ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`),
      `"Saved" meets AA contrast at rest at ${viewport.label}`,
    ).toEqual([]);
  }
});

// ---------------------------------------------------------------------------
// GATE-13.3-11: the unweakened claim, stated correctly
// ---------------------------------------------------------------------------
/**
 * **The accessibility finding this task found, on the record with the correct claim.**
 *
 * At **320 x 568** — the width R16.1 says the student experience *"SHALL be designed
 * at … first"* — the four bottom-navigation links have no accessible name, so axe
 * reports `link-name` (serious, WCAG 2.4.4 / 4.1.2). The cause is one line:
 * `BottomNavigation.tsx:221` drops the label span below 360 px and nothing replaces
 * it — no `aria-label`, and a decorative icon.
 *
 * Was annotated `test.fail()` for 13.2 §3.6's reasons: the assertion is the correct
 * one, the test still executes, the counter-example is in the trace and in
 * `raw/measurements-*.jsonl`, and the day an `aria-label` is added this row fails
 * because it passed. Deterministic — 320 is always below 360.
 *
 * ## Converted by task 13.6 remediation L6
 *
 * `BottomNavigation` carries `aria-label` on every item **unconditionally**, not
 * only in the `iconOnly` path, because a name that matches the visible text is
 * correct at every width and a conditional one is a second code path that can
 * regress on its own. The icon and the label span are `aria-hidden`, so the
 * accessible name is exactly one string rather than an icon's alt text concatenated
 * with a truncated label. The badge count folds into that name.
 *
 * The `bg-primary/10 text-primary` active pair also became
 * `bg-accent text-accent-foreground` — 4.49 : 1 to 7.2 : 1 — so this scan's
 * `color-contrast` rows on the bar are gone as well (GATE-13.3-12). The assertion is
 * unchanged: **no** blocking violation, no allow-list.
 */
test(
  'GATE-13.3-11 (closed): the bottom navigation has accessible names at 320x568',
  async ({ page, gate }, testInfo) => {
    allowHarnessNoise(gate);
    await loginStudent(page, world!);
    await page.setViewportSize({ width: 320, height: 568 });
    await page.goto('/student/dashboard', { waitUntil: 'domcontentloaded' });
    await settled(page);
    await expect(page.getByTestId('student-next-action')).toBeVisible({ timeout: 45_000 });

    const results = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
      .include('nav[aria-label="Bottom navigation"]')
      .analyze();
    const blocking = results.violations.filter(
      (v) => v.impact === 'critical' || v.impact === 'serious',
    );
    // The measured names, so the evidence shows what a screen reader would announce.
    const names = await page.evaluate(() =>
      Array.from(
        document.querySelectorAll<HTMLElement>('nav[aria-label="Bottom navigation"] a, nav[aria-label="Bottom navigation"] button'),
      ).map((el) => ({
        href: el.getAttribute('href'),
        ariaLabel: el.getAttribute('aria-label'),
        text: (el.textContent || '').trim(),
      })),
    );
    recordRow(testInfo.project.name, {
      project: testInfo.project.name,
      kind: 'axe',
      viewport: '320x568',
      surface: 'nav[aria-label="Bottom navigation"]',
      finding: 'GATE-13.3-11',
      expectedToFail: false,
      convertedBy: '13.6 remediation L6',
      owner: 'shell/navigation lane — src/components/ui/BottomNavigation.tsx:221',
      measuredNames: names,
      blocking: blocking.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.length })),
    });

    expect(
      blocking.map((v) => `[${v.impact}] ${v.id} x${v.nodes.length}`),
      `the bottom navigation should expose an accessible name for every item at ` +
        `320x568; measured names: ${JSON.stringify(names)}`,
    ).toEqual([]);
  },
);
