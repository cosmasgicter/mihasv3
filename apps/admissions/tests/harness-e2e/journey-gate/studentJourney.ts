/**
 * The student journey of the journey gate (SJR task 4.2, design R9-b, clauses 2.31,
 * 2.43-2.45, 3.11), as one function two specs run (fixall F1.8):
 *
 *   - `student-journey-gate.spec.ts`: the blocking gate on the harness stack, with the
 *     limiter on, a private bucket and 20-second signed URLs;
 *   - `student-journey-production.spec.ts`: Spec A task 6.3, once against a production
 *     host, with production's link lifetime (900 s by default) and storage outside the
 *     stack.
 *
 * The steps are `test.step` blocks over shared state, in order, exactly as the gate spec
 * had them. What differs between the two runs is only what `JourneyOptions` carries: the
 * signed-URL lifetime (step 7 checks it, step 8 waits it out), the school, its intake and
 * programme, the application-number prefix and the staff account that decides (step 13).
 */
import { request as playwrightRequest, type Browser, type BrowserContext, type Page, type TestInfo } from '@playwright/test';
import { test, expect } from './gate-fixtures';
import type { HarnessGate } from '../harness-fixtures';
import { STORAGE_ORIGIN } from './strictStatusGuard';
import { asUpload, makePdf, makePng } from './fixtures';
import {
  chooseProgrammeAndIntake,
  confirmSchoolAndFillPersonal,
  enterFiveGrades,
  gateEmail,
  GATE_INTAKE_OPTION,
  GATE_ORIGIN,
  GATE_SCHOOL_NAME,
  IDENTITY_INPUT,
  installUploadProgressProbe,
  observeUploads,
  openInPopup,
  openOrDownload,
  readUploadProgress,
  registerThroughUi,
  SLIP_INPUT,
  STAFF_DECIDER_EMAIL,
  STAFF_PASSWORD,
  viewLink,
} from './journey-steps';
import { escapeRegExp, type JourneyOptions } from './journeyOptions';

export { productionJourneyOptions } from './journeyOptions';
export type { JourneyOptions, JourneySchool } from './journeyOptions';

/** 1 Mbit/s in bytes per second, as CDP takes it. */
const UPLINK_BYTES_PER_SECOND = 125_000;
const IDENTITY_BYTES = 2_000_000;
const EXPIRY_MARGIN_MS = 5_000;

/** The harness stack's seeded school and decider, and its 20-second links. */
export const GATE_JOURNEY: JourneyOptions = {
  linkLifetimeSeconds: 20,
  school: {
    name: GATE_SCHOOL_NAME,
    intakeOption: GATE_INTAKE_OPTION,
    applicationPrefix: 'MIHAS',
    staffEmail: STAFF_DECIDER_EMAIL,
    staffPassword: STAFF_PASSWORD,
  },
};

/** The time the journey needs beyond its link-lifetime wait (the gate's own budget). */
export const JOURNEY_BASE_TIMEOUT_MS = 420_000;

export interface JourneyFixtures {
  page: Page;
  context: BrowserContext;
  gate: HarnessGate;
  browser: Browser;
  watchContext: (context: BrowserContext) => void;
}

export async function runStudentJourney(
  { page, context, gate, browser, watchContext }: JourneyFixtures,
  testInfo: TestInfo,
  options: JourneyOptions,
): Promise<void> {
  const { school } = options;
  const lifetimeSeconds = options.linkLifetimeSeconds;
  const linkLifetimeMs = lifetimeSeconds * 1000;
  const prefix = escapeRegExp(school.applicationPrefix);
  const applicationHeading = new RegExp(`Application #${prefix}`);
  // The one harness limitation the gate tolerates, and nothing wider: the harness edge's
  // Content-Security-Policy blocks the real gateway's card-widget script, which a harness
  // without a real gateway cannot load. Every other console error or failed call fails.
  gate.allowRequest('https://pay.lenco.co/js/v1/inline.js');
  gate.allowConsole('https://pay.lenco.co/js/v1/inline.js');
  await installUploadProgressProbe(context);
  const uploads = observeUploads(page);

  await test.step('1. register through the UI with a local-format phone', async () => {
    await registerThroughUi(page, gateEmail('journey', options.emailDomain));
  });

  await test.step('2. choose a programme and intake, confirm the assigned school, fill personal details', async () => {
    await chooseProgrammeAndIntake(page, school.intakeOption, school.programmeOption);
    await confirmSchoolAndFillPersonal(page, school.name);
  });

  await test.step('3. five grades survive a reload', async () => {
    await enterFiveGrades(page);
    await page.waitForLoadState('networkidle');
    await page.reload({ waitUntil: 'domcontentloaded' });
    await expect(page.getByText(/5\/5 unique minimum/)).toBeVisible({ timeout: 60_000 });
    await expect(page.locator('select')).toHaveCount(10);
  });

  const cdp = await context.newCDPSession(page);
  await test.step('4. throttle the uplink to 1 Mbit/s', async () => {
    await cdp.send('Network.enable');
    await cdp.send('Network.emulateNetworkConditions', {
      offline: false,
      latency: 150,
      downloadThroughput: -1,
      uploadThroughput: UPLINK_BYTES_PER_SECOND,
    });
  });

  await test.step('5. upload an identity PDF and a result slip PNG: one POST each, visible progress, real duration', async () => {
    await page.locator(IDENTITY_INPUT).setInputFiles(asUpload('identity.pdf', 'application/pdf', makePdf(IDENTITY_BYTES, 'Synthetic identity')));
    await expect(viewLink(page, 'NRC or passport')).toBeVisible({ timeout: 120_000 });
    const slip = await makePng(page, ['SYNTHETIC RESULT SLIP', 'Mathematics 3', 'English 3']);
    await page.locator(SLIP_INPUT).setInputFiles(asUpload('slip.png', 'image/png', slip));
    await expect(viewLink(page, 'Grade 12 result slip')).toBeVisible({ timeout: 120_000 });

    expect(uploads, 'exactly one upload POST per file').toHaveLength(2);
    expect(uploads.map((u) => u.status)).toEqual([201, 201]);
    const progress = await readUploadProgress(page);
    expect(
      progress.some((value) => value > 0 && value < 100),
      `a progressbar must show a value strictly between 0 and 100 (saw ${JSON.stringify(progress.slice(0, 12))})`,
    ).toBe(true);
    const identityMs = (uploads[0]!.finishedAt as number) - uploads[0]!.startedAt;
    const floorMs = ((0.8 * IDENTITY_BYTES) / UPLINK_BYTES_PER_SECOND) * 1000;
    expect(
      identityMs,
      `throttle not applied: the identity upload took ${identityMs} ms, under the ${floorMs} ms floor`,
    ).toBeGreaterThanOrEqual(floorMs);
  });

  await test.step('6. clear the throttle', async () => {
    await cdp.send('Network.emulateNetworkConditions', {
      offline: false,
      latency: 0,
      downloadThroughput: -1,
      uploadThroughput: -1,
    });
  });

  const documents = [
    { label: 'NRC or passport', type: /application\/pdf/, signature: '%PDF' },
    { label: 'Grade 12 result slip', type: /image\/png/, signature: '\u0089PNG' },
  ];
  const recorded: Array<{ label: string; url: string; at: number }> = [];

  await test.step('7. View opens each stored document from the storage host with the right bytes', async () => {
    for (const doc of documents) {
      const opened = await openInPopup(context, viewLink(page, doc.label), STORAGE_ORIGIN);
      expect(opened.status, `${doc.label}: the popup's main response`).toBe(200);
      expect(opened.contentType).toMatch(doc.type);
      expect(opened.url.startsWith(STORAGE_ORIGIN), 'served from the storage host').toBe(true);
      const query = new URL(opened.url).searchParams;
      expect(query.get('X-Amz-Signature'), 'the URL is signed').toBeTruthy();
      expect(query.get('X-Amz-Expires'), `the lifetime is the ${lifetimeSeconds} s this run configures`).toBe(
        String(lifetimeSeconds),
      );
      // The bytes: read while the URL is still valid, through a client of its own.
      const probe = await playwrightRequest.newContext();
      const bytes = (await (await probe.get(opened.url)).body()).subarray(0, 4).toString('latin1');
      await probe.dispose();
      expect(bytes).toBe(doc.signature);
      recorded.push({ label: doc.label, url: opened.url, at: opened.at });
      await opened.popup.close();
    }
  });

  await test.step('8. after the link expires it is refused, and View still works, also after a reload', async () => {
    const first = recorded[0]!;
    const remaining = first.at + linkLifetimeMs + EXPIRY_MARGIN_MS - Date.now();
    if (remaining > 0) await page.waitForTimeout(remaining);
    const probe = await playwrightRequest.newContext();
    const expired = await probe.get(first.url);
    await probe.dispose();
    expect(expired.status(), 'the expired signed URL is refused (expiry is real, the bucket is private)').toBe(403);

    const again = await openInPopup(context, viewLink(page, first.label), STORAGE_ORIGIN);
    expect(again.status, 'View after expiry').toBe(200);
    expect(again.url, 'a fresh signature, not the expired one').not.toBe(first.url);
    await again.popup.close();

    await page.reload({ waitUntil: 'domcontentloaded' });
    const afterReload = await openInPopup(context, viewLink(page, first.label), STORAGE_ORIGIN);
    expect(afterReload.status, 'View after a reload').toBe(200);
    await afterReload.popup.close();
  });

  await test.step('9. defer payment: Next is enabled and nothing says a payment is in progress', async () => {
    await page.getByRole('button', { name: /^Next step$/ }).click();
    await page.locator('button:has-text("Pay Later")').click();
    await page.getByRole('button', { name: 'Yes, pay later' }).click();
    const toReview = page.getByRole('button', { name: /^Next step$/ });
    await expect(toReview).toBeEnabled({ timeout: 60_000 });
    await expect(page.getByText(/Payment in progress/i)).toHaveCount(0);
    await toReview.click();
  });

  await test.step('10. confirm and Submit: one submit request, then the slip is on screen and downloads', async () => {
    const submits: number[] = [];
    page.on('response', (response) => {
      if (response.request().method() === 'POST' && /\/applications\/[^/]+\/submit\/$/.test(new URL(response.url()).pathname)) {
        submits.push(response.status());
      }
    });
    await page.getByText('I confirm that all information provided is accurate and complete.').click();
    await page.getByRole('button', { name: /^Submit application/ }).click();
    await expect(page.getByRole('heading', { name: /Application Submitted/i })).toBeVisible({ timeout: 90_000 });
    expect(submits, 'exactly one submit request, and it succeeded').toEqual([200]);
    await expect(page.getByText('Deferred').first()).toBeVisible();

    const slipButton = page.getByRole('button', { name: /Download slip/ });
    await expect(slipButton).toBeVisible();
    const download = await openOrDownload(context, page, slipButton, STORAGE_ORIGIN);
    expect(download.status, 'Download Slip').toBe(200);
    expect(download.contentType).toMatch(/application\/pdf/);
  });

  await test.step('11. a session whose access cookie is gone is restored, not sent to sign in', async () => {
    await context.clearCookies({ name: 'access_token' });
    await page.goto(`${GATE_ORIGIN}/student/status`, { waitUntil: 'domcontentloaded' });
    await expect(page.getByText(applicationHeading).first()).toBeVisible({ timeout: 60_000 });
    expect(page.url(), 'not redirected to sign in').not.toMatch(/\/auth\//);
  });

  await test.step('12. the application page opens the slip as a PDF from storage', async () => {
    const slip = page.getByTestId('official-document-application_slip');
    await expect(slip).toBeVisible({ timeout: 60_000 });
    const prepare = slip.getByRole('button', { name: /Prepare/ });
    const open = slip.getByRole('link', { name: /^Open/ });
    // The slip may already be generating after submission: the control then
    // reads "Preparing…" and is disabled until it turns into "Open". Click
    // Prepare only when it is an enabled action; "Open" must appear either way.
    await expect(prepare.or(open).first()).toBeVisible({ timeout: 60_000 });
    if ((await prepare.isVisible()) && (await prepare.isEnabled())) {
      await prepare.click({ timeout: 5_000 }).catch(async (error) => {
        // Swapped for "Open" (or went busy) between the check and the click.
        if ((await prepare.isVisible()) && (await prepare.isEnabled())) throw error;
      });
    }
    await expect(open).toBeVisible({ timeout: 90_000 });
    const opened = await openInPopup(context, open, STORAGE_ORIGIN);
    expect(opened.status, 'slip popup').toBe(200);
    expect(opened.contentType).toMatch(/application\/pdf/);
    const probe = await playwrightRequest.newContext();
    const head = (await (await probe.get(opened.url)).body()).subarray(0, 4).toString('latin1');
    await probe.dispose();
    expect(head).toBe('%PDF');
    await opened.popup.close();
  });

  await test.step('13. a seeded staff account reviews and approves with the payment deferred; the student opens the acceptance letter from storage', async () => {
    // The application number is what a staff member searches by.
    const numberText = (await page.getByText(new RegExp(`Application #${prefix}[\\w-]*`)).first().textContent()) ?? '';
    const applicationNumber = new RegExp(`#(${prefix}[\\w-]*)`).exec(numberText)?.[1];
    expect(applicationNumber, 'the student page shows its application number').toBeTruthy();

    const staffContext = await browser.newContext({ viewport: { width: 390, height: 844 } });
    watchContext(staffContext);
    const staff = await staffContext.newPage();
    const staffConsoleErrors: string[] = [];
    staff.on('console', (message) => {
      if (message.type() === 'error') staffConsoleErrors.push(message.text());
    });
    try {
      await staff.goto(`${GATE_ORIGIN}/auth/signin`, { waitUntil: 'domcontentloaded' });
      await staff.getByLabel(/email/i).first().fill(school.staffEmail);
      await staff.getByLabel('Password', { exact: true }).fill(school.staffPassword);
      await staff.getByRole('button', { name: /sign in/i }).click();
      await staff.waitForURL(/\/admin/, { timeout: 60_000 });

      // The roster filters by the `search` query parameter; the narrow layout keeps
      // the filter panel closed, so the staff member uses the link a person can share.
      await staff.goto(`${GATE_ORIGIN}/admin/applications?search=${encodeURIComponent(applicationNumber as string)}`, {
        waitUntil: 'domcontentloaded',
      });
      await staff.getByRole('button', { name: 'Open review' }).first().click({ timeout: 60_000 });

      // Submitted -> under review -> approved, with the payment still deferred.
      await staff.getByRole('button', { name: /^Review$/ }).click({ timeout: 60_000 });
      const approve = staff.getByRole('button', { name: /^Approve$/ });
      await expect(approve).toBeEnabled({ timeout: 60_000 });
      await approve.click();
      await staff.getByRole('button', { name: /^Approve$/ }).last().click();
      // The decision is recorded when Approve is no longer offered; the student's
      // page below is the proof that it reached the platform.
      await expect(staff.getByRole('button', { name: /^Approve$/ })).toHaveCount(0, { timeout: 60_000 });
      await staff.screenshot({ path: `${testInfo.outputDir}/staff-approved.png` });
    } finally {
      expect(staffConsoleErrors, 'no console errors on the staff pages').toEqual([]);
      await staffContext.close();
    }

    // The student sees the decision and opens the letter: a stored PDF.
    await page.goto(`${GATE_ORIGIN}/student/status`, { waitUntil: 'domcontentloaded' });
    const letter = page.getByTestId('official-document-acceptance_letter');
    await expect(letter).toBeVisible({ timeout: 60_000 });
    const prepare = letter.getByRole('button', { name: /Prepare/ });
    const open = letter.getByRole('link', { name: /^Open/ });
    await expect(prepare.or(open).first()).toBeVisible({ timeout: 60_000 });
    if ((await prepare.isVisible()) && (await prepare.isEnabled())) {
      await prepare.click({ timeout: 5_000 }).catch(async (error) => {
        if ((await prepare.isVisible()) && (await prepare.isEnabled())) throw error;
      });
    }
    await expect(open).toBeVisible({ timeout: 90_000 });
    const opened = await openInPopup(context, open, STORAGE_ORIGIN);
    expect(opened.status, 'letter popup').toBe(200);
    expect(opened.contentType).toMatch(/application\/pdf/);
    const probe = await playwrightRequest.newContext();
    const head = (await (await probe.get(opened.url)).body()).subarray(0, 4).toString('latin1');
    await probe.dispose();
    expect(head).toBe('%PDF');
    await opened.popup.close();
  });
}
