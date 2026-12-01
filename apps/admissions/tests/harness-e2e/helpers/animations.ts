import type { Page } from '@playwright/test';

/**
 * Wait until no finite CSS animation or transition is running (fixall F4).
 *
 * Several surfaces enter with an animation: the dashboard's sections fade up 20 px over
 * 300 ms, 0.08 s apart (`StaggerItem`), and the public tracker's help section slides up
 * after a 300 ms delay (`HelpSection.tsx`). Playwright's `toBeVisible()` is satisfied by an
 * element at opacity 0, so a box measured, or an axe contrast check run, as soon as the
 * page looks ready can read a half-faded, displaced element. On the CI runner, which is
 * slower than this machine, that happened twice: GATE-13.3-16 measured the dashboard's next
 * action 8.8 px low (run 46611714445), and the tracker's help text failed `color-contrast`
 * mid-fade (run 46637516413). At rest that text is #374151 on #f1f5f9, 7.59:1.
 *
 * An animation in its delay phase counts as running, so a delayed entrance is waited for
 * too. Infinite animations (a shimmer, a pulse) never finish and are ignored.
 *
 * `around`: wait only for animations on that element or on an element that contains it,
 * for a measurement of one element. Without it, every finite animation on the page, for a
 * whole-page scan. When `around` matches nothing there is nothing to wait for.
 */
export async function waitForFiniteAnimations(
  page: Page,
  options: { around?: string; timeout?: number } = {},
): Promise<void> {
  await page.waitForFunction(
    (around) => {
      const el = around ? document.querySelector(around) : null;
      if (around && !el) return true;
      return !document.getAnimations().some((animation) => {
        if (animation.playState !== 'running') return false;
        if (animation.effect?.getComputedTiming().iterations === Infinity) return false;
        if (!el) return true;
        const target = (animation.effect as KeyframeEffect | null)?.target;
        return target instanceof Element && target.contains(el);
      });
    },
    options.around ?? null,
    { timeout: options.timeout ?? 10_000, polling: 100 },
  );
}
