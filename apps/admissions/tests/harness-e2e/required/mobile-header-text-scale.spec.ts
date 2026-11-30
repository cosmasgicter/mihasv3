/**
 * Required harness check: the mobile page header and the page heading at enlarged
 * text (fixall F2.3).
 *
 * Seen in the finish-2026-11-21 run's screenshots of the student dashboard at 360 px:
 * with a 24 px root font the header's title read "Das…"; with a 32 px root font it was
 * cut to "D", the profile control was drawn over it, and the page heading broke inside
 * a word ("Welcom / e back,"). The header now keeps one row while the title fits beside
 * its controls and otherwise gives the title a full-width row of its own; its chrome and
 * the page's side padding below `sm` are pixels, so the text, not the space around it,
 * grows.
 *
 * Text is enlarged as in `bottom-navigation-text-scale.spec.ts`. At a 16 px root font
 * (the control), 24 px and 32 px, on 320x568, 360x640, 375x667, 390x844 and 412x915, on
 * the student's dashboard, this asserts:
 *
 * 1. the header's title shows its whole text: not cut, inside the header;
 * 2. no control in the header overlaps the title's text;
 * 3. no word of the page heading (`h1`) is split across two lines;
 * 4. the heading does not overflow its box, and the page does not scroll sideways;
 * 5. the page's content starts below the fixed header;
 * 6. at the default text size the header is the one 64 px row it was.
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

const ROOT_FONTS = [16, 24, 32] as const;

interface Box {
  left: number;
  right: number;
  top: number;
  bottom: number;
}

interface HeaderMeasurement {
  rootFontSize: string;
  viewport: { width: number; height: number };
  scrollWidth: number;
  layout: string | null;
  header: Box & { height: number };
  title: {
    text: string;
    scrollWidth: number;
    clientWidth: number;
    textOverflow: string;
    whiteSpace: string;
    lines: number;
    textBoxes: Box[];
  };
  controls: Array<Box & { name: string }>;
  heading: {
    text: string;
    scrollWidth: number;
    clientWidth: number;
    splitWords: string[];
  };
  mainContentTop: number;
}

let world: StudentWorld | undefined;

test.beforeAll(async () => {
  world = await buildStudentWorld('headertext');
});

test.afterAll(async () => {
  if (world) {
    await world.admin.ctx.dispose();
    world = undefined;
  }
});

async function measureHeader(page: Page): Promise<HeaderMeasurement> {
  return page.evaluate(() => {
    const root = document.documentElement;
    // The mobile page header: the fixed header that is rendered (the desktop one is
    // `display: none` below `md`).
    const header = Array.from(document.querySelectorAll<HTMLElement>('header')).find(
      (el) => getComputedStyle(el).position === 'fixed' && el.getBoundingClientRect().height > 0,
    );
    if (!header) throw new Error('the mobile page header is not on the page');
    const box = (r: DOMRect): Box => ({ left: r.left, right: r.right, top: r.top, bottom: r.bottom });
    // The title is the header's last visible paragraph (the scope label, when there
    // is one, comes first); the invisible measuring copies are spans.
    const paragraphs = Array.from(header.querySelectorAll<HTMLElement>('p'));
    const title = paragraphs[paragraphs.length - 1];
    if (!title) throw new Error('the header has no title');
    const titleRange = document.createRange();
    titleRange.selectNodeContents(title);
    const textBoxes = Array.from(titleRange.getClientRects()).map(box);
    const lines = new Set(textBoxes.map((r) => Math.round(r.top))).size;
    const titleStyle = getComputedStyle(title);
    const controls = Array.from(header.querySelectorAll<HTMLElement>('button, a[href]'))
      .filter((el) => {
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden';
      })
      .map((el) => ({ ...box(el.getBoundingClientRect()), name: el.getAttribute('aria-label') ?? el.textContent ?? '' }));

    const h1 = document.querySelector<HTMLElement>('main h1');
    if (!h1) throw new Error('the page has no h1');
    // A word is split when its characters lie on more than one line.
    const splitWords: string[] = [];
    const walker = document.createTreeWalker(h1, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const text = node.textContent ?? '';
      const pattern = /\S+/g;
      for (let match = pattern.exec(text); match; match = pattern.exec(text)) {
        const range = document.createRange();
        range.setStart(node, match.index);
        range.setEnd(node, match.index + match[0].length);
        const tops = new Set(
          Array.from(range.getClientRects())
            .filter((r) => r.width > 0)
            .map((r) => Math.round(r.top)),
        );
        if (tops.size > 1) splitWords.push(match[0]);
      }
    }
    const main = document.querySelector<HTMLElement>('main');
    const firstContent = main?.querySelector<HTMLElement>('h1');
    return {
      rootFontSize: getComputedStyle(root).fontSize,
      viewport: { width: root.clientWidth, height: window.innerHeight },
      scrollWidth: root.scrollWidth,
      layout: header.getAttribute('data-title-layout'),
      header: { ...box(header.getBoundingClientRect()), height: header.getBoundingClientRect().height },
      title: {
        text: (title.textContent ?? '').trim(),
        scrollWidth: title.scrollWidth,
        clientWidth: title.clientWidth,
        textOverflow: titleStyle.textOverflow,
        whiteSpace: titleStyle.whiteSpace,
        lines,
        textBoxes,
      },
      controls,
      heading: {
        text: (h1.textContent ?? '').trim(),
        scrollWidth: h1.scrollWidth,
        clientWidth: h1.clientWidth,
        splitWords,
      },
      mainContentTop: firstContent ? firstContent.getBoundingClientRect().top : 0,
    };
  });
}

function intersects(a: Box, b: Box): boolean {
  return Math.min(a.right, b.right) - Math.max(a.left, b.left) > 0.5 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 0.5;
}

for (const viewport of VIEWPORTS) {
  for (const rootPx of ROOT_FONTS) {
    test(`student dashboard: the header title is whole, uncovered, and the heading keeps its words at a ${rootPx} px root font, ${viewport.width}x${viewport.height}`, async ({
      page,
      gate,
    }, testInfo) => {
      allowHarnessNoise(gate);
      await loginStudent(page, world!);
      await page.setViewportSize(viewport);
      await page.addInitScript((px) => {
        const apply = () => {
          document.documentElement?.style.setProperty('font-size', `${px}px`);
        };
        apply();
        document.addEventListener('DOMContentLoaded', apply, { once: true });
      }, rootPx);
      await page.goto('/student/dashboard', { waitUntil: 'domcontentloaded' });
      await settled(page);
      await expect(page.getByTestId('student-next-action')).toBeVisible({ timeout: 45_000 });
      await expect(page.locator('main h1')).toBeVisible();
      await page.waitForTimeout(400);

      const m = await measureHeader(page);
      await testInfo.attach(`mobile-header-${viewport.width}x${viewport.height}-${rootPx}px.json`, {
        body: JSON.stringify(m, null, 2),
        contentType: 'application/json',
      });
      console.log(
        `[header-text-scale] ${testInfo.project.name} ${viewport.width}x${viewport.height} root=${rootPx}px: ` +
          `layout=${m.layout} header=${m.header.height.toFixed(1)} title="${m.title.text}" lines=${m.title.lines} ` +
          `scroll=${m.title.scrollWidth}/${m.title.clientWidth} h1="${m.heading.text}" split=[${m.heading.splitWords.join(',')}] ` +
          `mainTop=${m.mainContentTop.toFixed(1)} scrollWidth=${m.scrollWidth}`,
      );

      expect(m.rootFontSize, 'the root font is applied').toBe(`${rootPx}px`);
      const { width: vw } = m.viewport;
      // Each criterion is a soft assertion, so a failing run reports all of them.

      // 1. The title's whole text: not cut and inside the header.
      expect.soft(m.title.text, 'the header names the page').toBe('Dashboard');
      expect.soft(m.title.scrollWidth, 'the title is not cut').toBeLessThanOrEqual(m.title.clientWidth + 0.5);
      for (const r of m.title.textBoxes) {
        expect.soft(r.left, 'the title starts inside the header').toBeGreaterThanOrEqual(m.header.left - 0.5);
        expect.soft(r.right, 'the title ends inside the header').toBeLessThanOrEqual(m.header.right + 0.5);
        expect.soft(r.bottom, 'the title ends inside the header').toBeLessThanOrEqual(m.header.bottom + 0.5);
      }

      // 2. No control over the title.
      for (const control of m.controls) {
        for (const r of m.title.textBoxes) {
          expect.soft(intersects(control, r), `"${control.name}" does not overlap the title`).toBe(false);
        }
      }

      // 3 and 4. The heading keeps its words and its box.
      expect.soft(m.heading.splitWords, `no word of "${m.heading.text}" is split across lines`).toEqual([]);
      expect.soft(m.heading.scrollWidth, 'the heading does not overflow').toBeLessThanOrEqual(m.heading.clientWidth + 0.5);
      expect.soft(m.scrollWidth, 'the page does not scroll sideways').toBeLessThanOrEqual(vw + 0.5);

      // 5. The content starts below the header.
      expect
        .soft(m.mainContentTop, 'the page heading starts below the fixed header')
        .toBeGreaterThanOrEqual(m.header.bottom - 0.5);

      // 6. The control: one 64 px row.
      if (rootPx === 16) {
        expect.soft(m.title.lines, 'at the default text size the title is one line').toBe(1);
        expect.soft(Math.round(m.header.height), 'at the default text size the header is 64 px').toBe(64);
      }
    });
  }
}
