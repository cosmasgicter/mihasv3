import { defineConfig, devices } from '@playwright/test';
import { harnessLaunchOptions } from './tests/harness-e2e/helpers/host-resolver';
import {
  evidenceDirRelative,
  EVIDENCE_RUN_ID_ENV,
} from './tests/harness-e2e/helpers/evidence-dir';

/**
 * Spec A task 6.3's journey against a production host (fixall F1.8):
 * `tests/harness-e2e/journey-gate/student-journey-production.spec.ts`, and nothing else.
 *
 * Never run by the journey gate, the broad matrix or CI. It has no default origin: the
 * app origin must be named in `JOURNEY_GATE_ORIGIN` (or `PLAYWRIGHT_BASE_URL`), and the
 * spec refuses to start without its school and staff variables. The browser keeps the
 * harness rule that an unlisted host name does not resolve; `HARNESS_HOST_RESOLVER_PASS`
 * lets the named production hosts (app, API, storage, the card widget) resolve through
 * the system resolver, and `HARNESS_HOST_RESOLVER_MAP` maps names onto loopback ports for
 * a rehearsal or an SSH tunnel. The harness fixtures' gates all apply: console errors,
 * failed requests, outside hosts (list the production hosts in
 * `HARNESS_EXTRA_STACK_HOSTS`), and the journey gate's 429 / 5xx / unsigned-storage
 * guard. The procedure is in `docs/runbooks/new-server-deploy.md`, section 7.
 *
 * TLS is verified unless `JOURNEY_IGNORE_HTTPS_ERRORS=1`, which only a rehearsal behind a
 * throwaway certificate authority should set.
 */
const baseURL = (process.env.PLAYWRIGHT_BASE_URL || process.env.JOURNEY_GATE_ORIGIN || '').replace(/\/$/, '');
if (!baseURL) {
  throw new Error(
    'playwright.journey-production.config.ts: set JOURNEY_GATE_ORIGIN to the app origin (docs/runbooks/new-server-deploy.md, section 7)',
  );
}
process.env.JOURNEY_GATE_ORIGIN = process.env.JOURNEY_GATE_ORIGIN || baseURL;
process.env[EVIDENCE_RUN_ID_ENV] =
  process.env[EVIDENCE_RUN_ID_ENV] || new Date().toISOString().replace(/[:.]/g, '-');
delete process.env.V2_EVIDENCE_TASK_DIRS;
const EVIDENCE_REL = evidenceDirRelative('journey-production');
const channel = process.env.HARNESS_PW_CHANNEL || undefined;

// `statusAwareDefaults` is the harness fixtures' option (harness-fixtures.ts).
export default defineConfig<{ statusAwareDefaults: boolean }>({
  testDir: './tests/harness-e2e/journey-gate',
  testMatch: /student-journey-production\.spec\.ts$/,
  forbidOnly: true,
  retries: 0,
  workers: 1,
  // The spec sets its own budget from the link lifetime; this is only the ceiling.
  timeout: 3_600_000,
  expect: { timeout: 30_000 },
  outputDir: './test-results/journey-production-artifacts',
  reporter: [
    ['list'],
    ['json', { outputFile: `../../${EVIDENCE_REL}/playwright-report.json` }],
  ],
  use: {
    baseURL,
    trace: 'on',
    screenshot: 'only-on-failure',
    ignoreHTTPSErrors: process.env.JOURNEY_IGNORE_HTTPS_ERRORS === '1',
    launchOptions: harnessLaunchOptions,
    actionTimeout: 30_000,
    navigationTimeout: 60_000,
    statusAwareDefaults: true,
  },
  projects: [
    {
      name: 'journey-production-mobile',
      use: { ...devices['iPhone 13'], browserName: 'chromium', channel },
    },
  ],
});
