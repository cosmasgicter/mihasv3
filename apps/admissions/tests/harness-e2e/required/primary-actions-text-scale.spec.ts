/**
 * Required harness check: the primary actions on the student dashboard and in the
 * application wizard wrap at enlarged text instead of spilling out (fixall F2.4,
 * finding W2-R1-6).
 *
 * At 320 px with a 32 px root font the dashboard's next action "Upload your NRC or
 * passport" needed 190 px in a 174 px button (finish-2026-11-21, W2 review). Decided
 * 2026-11-30 under the owner's full approval: primary actions wrap. Their horizontal
 * padding is smaller at narrow widths, the arrow icon stays after the text and hidden
 * from assistive technology, and the minimum height grows with the text.
 *
 * Text is enlarged as in `bottom-navigation-text-scale.spec.ts`. At 100% (the
 * control), 150% and 200% text, on 320x568, 360x640, 375x667, 390x844 and 412x915, on
 * the dashboard and on every wizard step reached by its deep link, this asserts for
 * every visible primary action (a `Button` with the primary or success surface):
 *
 * 1. it lies inside the viewport and does not overflow its own box;
 * 2. its whole text lies inside it, and it wraps between words: a word is broken only
 *    when that word alone is wider than the action's content box;
 * 3. an arrow icon sits after the text (beside its last line, or below it when the two
 *    do not fit side by side), inside the action, hidden from assistive technology;
 * 4. it is at least 44 px tall and tall enough for its text;
 * 5. the page does not scroll sideways.
 *
 * The wizard's draft-choice screen (a bare visit with a saved draft) is measured too,
 * for its "Start a new application" action, which wraps the same way but is the
 * outline variant while drafts are listed, so it is picked by its name (fixall F2.4,
 * review finding F2-R1-5).
 *
 * Not measured here, and why (F2-R1-5): the success screen's "Download slip" renders
 * only in the wizard's in-memory state after the student's own submission, and the
 * assignment recovery panel's "Choose another intake" only when the assignment
 * preview answers NO_ELIGIBLE_OFFERING or a submit-time reassignment fails. Neither is
 * reachable by a URL; each case would need a whole submission or a catalogue change.
 * Both use the same wrapping classes and Button sizes as the actions measured here.
 *
 * Runs with the strict harness gates in both required projects; measurements are
 * attached as JSON.
 */
import { test, expect, type Page } from '../harness-fixtures';
import {
  allowHarnessNoise,
  buildStudentWorld,
  loginStudent,
  settled,
  type StudentWorld,
} from '../helpers/surfaces-13-3';

const VIEWPORTS = [
  { width: 320, height: 568 },
  { width: 360, height: 640 },
  { width: 375, height: 667 },
  { width: 390, height: 844 },
  { width: 412, height: 915 },
] as const;

const TEXT_SIZES = [
  { label: '100', rootPx: 16 },
  { label: '150', rootPx: 24 },
  { label: '200', rootPx: 32 },
] as const;

const WIZARD_STEPS = ['program', 'assignedSchool', 'personal', 'education', 'payment', 'submit'] as const;

interface Box {
  left: number;
  right: number;
  top: number;
  bottom: number;
}

interface ActionMeasurement extends Box {
  text: string;
  width: number;
  height: number;
  scrollWidth: number;
  clientWidth: number;
  textBoxes: Box[];
  /** Words whose characters lie on more than one line, with their one-line width. */
  splitWords: Array<{ word: string; width: number }>;
  /** The action's content width: the most a word can have on a line of its own. */
  contentWidth: number;
  arrow: (Box & { ariaHidden: string | null }) | null;
}

interface PageMeasurement {
  page: string;
  rootFontSize: string;
  viewport: { width: number; height: number };
  scrollWidth: number;
  actions: ActionMeasurement[];
}

let world: StudentWorld | undefined;

test.beforeAll(async () => {
  world = await buildStudentWorld('primarytext');
});

test.afterAll(async () => {
  if (world) {
    await world.admin.ctx.dispose();
    world = undefined;
  }
});

async function measurePrimaryActions(page: Page, label: string, named: string[] = []): Promise<PageMeasurement> {
  return page.evaluate(({ pageLabel, names }) => {
    const root = document.documentElement;
    const box = (r: DOMRect) => ({ left: r.left, right: r.right, top: r.top, bottom: r.bottom });
    const primary = Array.from(document.querySelectorAll<HTMLElement>('[data-text-role="control"]')).filter((el) => {
      const r = el.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) return false;
      const style = getComputedStyle(el);
      if (style.visibility === 'hidden' || style.display === 'none') return false;
      const text = (el.textContent ?? '').trim().replace(/\s+/g, ' ');
      return el.classList.contains('bg-primary') || el.classList.contains('bg-success') || names.includes(text);
    });
    /** A word's width on one line, in the font the action sets it in. */
    const oneLineWidth = (word: string, ref: Element): number => {
      const cs = getComputedStyle(ref);
      const probe = document.createElement('span');
      probe.style.position = 'absolute';
      probe.style.visibility = 'hidden';
      probe.style.whiteSpace = 'nowrap';
      probe.style.fontFamily = cs.fontFamily;
      probe.style.fontSize = cs.fontSize;
      probe.style.fontWeight = cs.fontWeight;
      probe.style.fontStyle = cs.fontStyle;
      probe.style.letterSpacing = cs.letterSpacing;
      probe.style.textTransform = cs.textTransform;
      probe.textContent = word;
      document.body.appendChild(probe);
      const width = probe.getBoundingClientRect().width;
      probe.remove();
      return width;
    };
    const actions = primary.map((el) => {
      const r = el.getBoundingClientRect();
      const elStyle = getComputedStyle(el);
      const contentWidth =
        el.clientWidth - (parseFloat(elStyle.paddingLeft) || 0) - (parseFloat(elStyle.paddingRight) || 0);
      const textNodes: Text[] = [];
      const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        if ((node.textContent ?? '').trim() && !node.parentElement?.closest('svg')) textNodes.push(node as Text);
      }
      const textBoxes: ReturnType<typeof box>[] = [];
      const splitWords: Array<{ word: string; width: number }> = [];
      for (const node of textNodes) {
        const whole = document.createRange();
        whole.selectNodeContents(node);
        textBoxes.push(...Array.from(whole.getClientRects()).filter((rect) => rect.width > 0).map(box));
        const text = node.textContent ?? '';
        const pattern = /\S+/g;
        for (let match = pattern.exec(text); match; match = pattern.exec(text)) {
          const range = document.createRange();
          range.setStart(node, match.index);
          range.setEnd(node, match.index + match[0].length);
          const tops = new Set(
            Array.from(range.getClientRects())
              .filter((rect) => rect.width > 0)
              .map((rect) => Math.round(rect.top)),
          );
          if (tops.size > 1) splitWords.push({ word: match[0], width: oneLineWidth(match[0], node.parentElement ?? el) });
        }
      }
      const arrowSvg = el.querySelector<SVGElement>('svg.lucide-arrow-right');
      return {
        text: (el.textContent ?? '').trim().replace(/\s+/g, ' '),
        ...box(r),
        width: r.width,
        height: r.height,
        scrollWidth: el.scrollWidth,
        clientWidth: el.clientWidth,
        textBoxes,
        splitWords,
        contentWidth,
        arrow: arrowSvg ? { ...box(arrowSvg.getBoundingClientRect()), ariaHidden: arrowSvg.getAttribute('aria-hidden') } : null,
      };
    });
    return {
      page: pageLabel,
      rootFontSize: getComputedStyle(root).fontSize,
      viewport: { width: root.clientWidth, height: window.innerHeight },
      scrollWidth: root.scrollWidth,
      actions,
    };
  }, { pageLabel: label, names: named });
}

async function openWizardStep(page: Page, applicationId: string, step: string): Promise<void> {
  await page.goto(`/student/application-wizard?mode=resume&draftId=${applicationId}&step=${step}`, {
    waitUntil: 'domcontentloaded',
  });
  await expect(page.getByTestId('wizard-action-bar')).toBeVisible({ timeout: 60_000 });
  await expect(page.locator('.beanola-preloader')).toHaveCount(0, { timeout: 30_000 });
  await settled(page);
  await page.waitForTimeout(400);
}

function check(m: PageMeasurement): void {
  const { width: vw } = m.viewport;
  expect.soft(m.scrollWidth, `${m.page}: the page does not scroll sideways`).toBeLessThanOrEqual(vw + 0.5);
  for (const a of m.actions) {
    const at = `${m.page}: "${a.text}" [${a.left.toFixed(1)}, ${a.right.toFixed(1)}] in ${vw} px`;
    expect.soft(a.left, `${at} starts inside the viewport`).toBeGreaterThanOrEqual(-0.5);
    expect.soft(a.right, `${at} ends inside the viewport`).toBeLessThanOrEqual(vw + 0.5);
    expect.soft(a.scrollWidth, `${at} does not overflow its own box`).toBeLessThanOrEqual(a.clientWidth + 0.5);
    for (const t of a.textBoxes) {
      expect.soft(t.left, `${at}: its text starts inside it`).toBeGreaterThanOrEqual(a.left - 0.5);
      expect.soft(t.right, `${at}: its text ends inside it`).toBeLessThanOrEqual(a.right + 0.5);
      expect.soft(t.top, `${at}: its text is not cut at the top`).toBeGreaterThanOrEqual(a.top - 0.5);
      expect.soft(t.bottom, `${at}: its text is not cut at the bottom`).toBeLessThanOrEqual(a.bottom + 0.5);
    }
    // A label wraps between words. It may break inside a word only when that word,
    // alone on a line, is wider than the action's content box.
    const unforced = a.splitWords.filter((s) => s.width <= a.contentWidth + 0.5).map((s) => s.word);
    expect.soft(unforced, `${at}: no word that fits on a line of its own is split (content ${a.contentWidth.toFixed(1)} px)`).toEqual([]);
    expect.soft(a.height, `${at} is at least 44 px tall`).toBeGreaterThanOrEqual(43.5);
    if (a.arrow) {
      // After the text: beside its last line, to the right, or on a line below it.
      const lastTop = Math.max(...a.textBoxes.map((t) => t.top));
      const lastLine = a.textBoxes.filter((t) => Math.abs(t.top - lastTop) < 1);
      const lastLineRight = Math.max(...lastLine.map((t) => t.right));
      const textBottom = Math.max(...a.textBoxes.map((t) => t.bottom));
      const besideLastLine =
        a.arrow.left >= lastLineRight - 0.5 && a.arrow.top < Math.max(...lastLine.map((t) => t.bottom));
      const belowText = a.arrow.top >= textBottom - 0.5;
      expect.soft(besideLastLine || belowText, `${at}: the arrow comes after the text`).toBe(true);
      expect.soft(a.arrow.left, `${at}: the arrow is inside the action`).toBeGreaterThanOrEqual(a.left - 0.5);
      expect.soft(a.arrow.right, `${at}: the arrow is inside the action`).toBeLessThanOrEqual(a.right + 0.5);
      expect.soft(a.arrow.bottom, `${at}: the arrow is inside the action`).toBeLessThanOrEqual(a.bottom + 0.5);
      expect.soft(a.arrow.ariaHidden, `${at}: the arrow is hidden from assistive technology`).toBe('true');
    }
  }
}

for (const viewport of VIEWPORTS) {
  for (const size of TEXT_SIZES) {
    test(`the dashboard's and the wizard's primary actions wrap and stay whole at ${size.label}% text, ${viewport.width}x${viewport.height}`, async ({
      page,
      gate,
    }, testInfo) => {
      test.setTimeout(240_000);
      allowHarnessNoise(gate);
      await loginStudent(page, world!);
      await page.setViewportSize(viewport);
      await page.addInitScript((px) => {
        const apply = () => {
          document.documentElement?.style.setProperty('font-size', `${px}px`);
        };
        apply();
        document.addEventListener('DOMContentLoaded', apply, { once: true });
      }, size.rootPx);

      const measured: PageMeasurement[] = [];
      await page.goto('/student/dashboard', { waitUntil: 'domcontentloaded' });
      await settled(page);
      await expect(page.getByTestId('next-action-primary')).toBeVisible({ timeout: 45_000 });
      await page.waitForTimeout(400);
      measured.push(await measurePrimaryActions(page, 'dashboard'));

      for (const step of WIZARD_STEPS) {
        await openWizardStep(page, world!.draftApplicationId, step);
        measured.push(await measurePrimaryActions(page, `wizard ${step}`));
      }

      // The draft-choice screen: a bare visit with a saved draft stops there.
      await page.goto('/student/application-wizard', { waitUntil: 'domcontentloaded' });
      const startNew = page.getByRole('button', { name: 'Start a new application' });
      await expect(startNew).toBeVisible({ timeout: 60_000 });
      await expect(page.locator('.beanola-preloader')).toHaveCount(0, { timeout: 30_000 });
      await settled(page);
      await page.waitForTimeout(400);
      const choice = await measurePrimaryActions(page, 'wizard draft choice', ['Start a new application']);
      expect(
        choice.actions.some((a) => a.text === 'Start a new application'),
        'the draft-choice screen\'s "Start a new application" is measured',
      ).toBe(true);
      measured.push(choice);

      await testInfo.attach(`primary-actions-${viewport.width}x${viewport.height}-${size.label}.json`, {
        body: JSON.stringify(measured, null, 2),
        contentType: 'application/json',
      });
      for (const m of measured) {
        console.log(
          `[primary-actions] ${testInfo.project.name} ${viewport.width}x${viewport.height} ${size.label}% ${m.page}: ` +
            m.actions
              .map(
                (a) =>
                  `"${a.text}" ${a.width.toFixed(0)}x${a.height.toFixed(0)} scroll=${a.scrollWidth}/${a.clientWidth} lines=${new Set(a.textBoxes.map((t) => Math.round(t.top))).size}` +
                  (a.splitWords.length
                    ? ` split=[${a.splitWords.map((s) => `${s.word}:${s.width.toFixed(0)}/${a.contentWidth.toFixed(0)}`).join(',')}]`
                    : ''),
              )
              .join('; '),
        );
      }

      expect(measured[0].rootFontSize, 'the root font is applied').toBe(`${size.rootPx}px`);
      expect(measured[0].actions.length, 'the dashboard shows its primary next action').toBeGreaterThan(0);
      for (const m of measured) check(m);
    });
  }
}
