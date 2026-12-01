/**
 * The student's UI steps, shared by the journey-gate specs (SJR task 4.2).
 *
 * Each helper drives the real interface the way the by-hand recipes in the SJR
 * evidence do. None of them reads or writes the database or calls an API a student's
 * browser would not.
 */
import { errors, expect, type BrowserContext, type Locator, type Page, type Response } from '@playwright/test';
import { tenantOrigin } from '../helpers/api';

/** The seeded school host the gate registers on (an example tenant, not the platform). */
export const GATE_TENANT_HOST = 'mihas.localhost';
/**
 * Where the mobile journey runs. On the harness, the seeded school's own host. A
 * production-shaped stack serves only its app, API and jobs hosts (the production
 * Caddyfile has no tenant site), so a run against one sets `JOURNEY_GATE_ORIGIN` to its app
 * origin, the shared portal, where the same programme and intake route to the same school.
 */
export const GATE_ORIGIN = process.env.JOURNEY_GATE_ORIGIN?.replace(/\/$/, '') || tenantOrigin(GATE_TENANT_HOST);
/** A phone in the local format the registration form must accept (R8-b). */
export const GATE_PHONE_LOCAL = '0971234567';
export const GATE_PASSWORD = 'HarnessStudent123';
/** The seeded staff account that can decide (SJR R7-a): `review`, nothing else. */
export const STAFF_DECIDER_EMAIL = `decider@${GATE_TENANT_HOST}`;
/** The harness's committed, non-secret seed password (`harness/harness.env`). */
export const STAFF_PASSWORD = process.env.HARNESS_TENANT_ADMIN_PASSWORD || 'HarnessTenant123!';

export const IDENTITY_INPUT = 'input[type=file][aria-label="Upload NRC or passport"]';
export const SLIP_INPUT = 'input[type=file][aria-label="Upload Grade 12 result slip"]';
export const UPLOAD_PATH = '/api/v1/documents/upload/';

/** The school the harness seeds and the gate applies to (an example tenant). */
export const GATE_SCHOOL_NAME = 'Mikango Institute of Health & Allied Sciences';
export const GATE_INTAKE_OPTION = /MIHAS January 2027/;

export function gateEmail(tag: string, domain = 'example.com'): string {
  return `gate.${tag}.${Date.now()}${Math.floor(Math.random() * 1e4)}@${domain}`;
}

/** Step 1: register through the form, with a local-format phone number. */
export async function registerThroughUi(page: Page, email: string): Promise<void> {
  await page.goto(`${GATE_ORIGIN}/auth/signup`, { waitUntil: 'domcontentloaded' });
  await page.fill('input[name=first_name]', 'Gate');
  await page.fill('input[name=last_name]', 'Student');
  await page.fill('input[name=email]', email);
  await page.fill('input[name=phone]', GATE_PHONE_LOCAL);
  await page.fill('input[name=password]', GATE_PASSWORD);
  await page.fill('input[name=confirmPassword]', GATE_PASSWORD);
  await page.click('button[type=submit]');
  await page.waitForURL(/\/student\/dashboard/, { timeout: 60_000 });
}

/** Step 2a: choose the seeded programme and this school's intake; the wizard lands on Step 2. */
export async function chooseProgrammeAndIntake(
  page: Page,
  intakeOption: RegExp = GATE_INTAKE_OPTION,
  programmeOption?: RegExp,
): Promise<void> {
  await page.goto(`${GATE_ORIGIN}/student/application-wizard?mode=new`, { waitUntil: 'domcontentloaded' });
  await page.locator('button:has-text("Select programme")').click();
  const programmes = page.getByRole('option');
  await (programmeOption ? page.getByRole('option', { name: programmeOption }) : programmes).first().click();
  await page.locator('button:has-text("Select intake")').click();
  await page.getByRole('option', { name: intakeOption }).click();
  await page.getByRole('button', { name: /^Next step$/ }).click();
}

/** Step 2b: the assigned school is confirmed, then personal details are filled in. */
export async function confirmSchoolAndFillPersonal(page: Page, schoolName: string = GATE_SCHOOL_NAME): Promise<void> {
  await expect(page.getByText(schoolName).first()).toBeVisible({
    timeout: 60_000,
  });
  await page.getByRole('button', { name: /^Next step$/ }).click();
  const fill = async (name: string, value: string) => {
    const input = page.locator(`input[name=${name}]`);
    await expect(input).toBeVisible({ timeout: 60_000 });
    if (!(await input.inputValue())) await input.fill(value);
  };
  await fill('full_name', 'Gate Student');
  await fill('nrc_number', '123456/78/1');
  await fill('date_of_birth', '2004-05-04');
  await fill('phone', '+260971234567');
  await fill('country', 'Zambia');
  await fill('residence_town', 'Lusaka');
  await page.locator('button:has-text("Select sex")').click();
  await page.getByRole('option', { name: 'Male', exact: true }).first().click();
  await page.getByRole('button', { name: /^Next step$/ }).click();
  await expect(page.locator('input[type=file]').first()).toBeAttached({ timeout: 60_000 });
}

/** Step 3: five distinct subjects with a grade each. Returns the draft id from the URL. */
export async function enterFiveGrades(page: Page): Promise<string> {
  for (let i = 1; i <= 5; i += 1) {
    if (i === 1) await page.locator('button:has-text("Add First Subject")').click();
    else await page.locator('button[aria-label="Add another subject"]').last().click();
    const subject = page.locator('select').nth(2 * (i - 1));
    const grade = page.locator('select').nth(2 * (i - 1) + 1);
    await expect(grade).toBeVisible();
    const values = await subject
      .locator('option')
      .evaluateAll((options) =>
        options
          .filter((o) => !(o as HTMLOptionElement).disabled && (o as HTMLOptionElement).value && !(o as HTMLOptionElement).value.startsWith('__'))
          .map((o) => (o as HTMLOptionElement).value),
      );
    await subject.selectOption(values[i]!);
    await grade.selectOption({ index: 3 });
  }
  await expect(page.getByText(/5\/5 unique minimum/)).toBeVisible();
  const draftId = new URL(page.url()).searchParams.get('draftId');
  expect(draftId, 'the wizard URL should carry the draft id').toBeTruthy();
  return draftId as string;
}

export interface UploadObservation {
  method: string;
  status: number | null;
  startedAt: number;
  finishedAt: number | null;
}

/** Record every upload POST (request start, response end) made by the page. */
export function observeUploads(page: Page): UploadObservation[] {
  const seen: UploadObservation[] = [];
  const open = new Map<unknown, UploadObservation>();
  page.on('request', (request) => {
    if (request.method() !== 'POST' || !new URL(request.url()).pathname.endsWith(UPLOAD_PATH)) return;
    const record: UploadObservation = { method: 'POST', status: null, startedAt: Date.now(), finishedAt: null };
    open.set(request, record);
    seen.push(record);
  });
  page.on('response', (response) => {
    const record = open.get(response.request());
    if (!record) return;
    record.status = response.status();
    record.finishedAt = Date.now();
  });
  return seen;
}

/** Sample every upload progress bar's value for the whole page lifetime (registered before navigation). */
export async function installUploadProgressProbe(context: BrowserContext): Promise<void> {
  await context.addInitScript(() => {
    const w = window as unknown as { __uploadProgress: number[] };
    w.__uploadProgress = [];
    const sample = () => {
      document.querySelectorAll('[role="progressbar"]').forEach((el) => {
        const label = el.getAttribute('aria-label') || '';
        const now = el.getAttribute('aria-valuenow');
        if (label.startsWith('Upload progress') && now !== null) w.__uploadProgress.push(Number(now));
      });
    };
    new MutationObserver(sample).observe(document, { subtree: true, childList: true, attributes: true });
  });
}

export function readUploadProgress(page: Page): Promise<number[]> {
  return page.evaluate(() => (window as unknown as { __uploadProgress?: number[] }).__uploadProgress ?? []);
}

/** How long {@link prepareIfOffered} lets the enabled check wait for its element. */
export const PREPARE_ENABLED_CHECK_MS = 1_000;

/**
 * Press an official document's "Prepare" if it is an enabled action now; otherwise leave
 * it (fixall F4-R1-4). The caller then requires "Open" to appear, as before.
 *
 * The control changes on its own: a slip the platform is already generating reads
 * "Preparing…" (disabled) and becomes "Open" when it is ready, and neither matches
 * `/Prepare/`. `isVisible()` answers at once, but `isEnabled()` waits for a matching
 * element for the whole action timeout, so a "Prepare" seen by `isVisible()` and gone a
 * moment later made the unbounded check wait 30 s and fail the journey gate at step 12
 * (F4's final local pass). The enabled check is bounded, and its expiry reads as "not an
 * enabled action now". Any other error still fails.
 */
export async function prepareIfOffered(prepare: Locator): Promise<void> {
  const offered = async (): Promise<boolean> =>
    (await prepare.isVisible()) &&
    (await prepare.isEnabled({ timeout: PREPARE_ENABLED_CHECK_MS }).catch((error: unknown) => {
      if (error instanceof errors.TimeoutError) return false;
      throw error;
    }));
  if (!(await offered())) return;
  await prepare.click({ timeout: 5_000 }).catch(async (error) => {
    // Swapped for "Open" (or went busy) between the check and the click.
    if (await offered()) throw error;
  });
}

/** The View link for a document row, by the label its requirement card carries. */
export function viewLink(page: Page, requirementLabel: string): Locator {
  return page.getByRole('link', { name: new RegExp(`^View\\s+${requirementLabel}`, 'i') });
}

export interface OpenedDocument {
  /** The signed storage URL the popup landed on (contains a signature: never log it). */
  url: string;
  status: number;
  contentType: string;
  /** Wall-clock time the popup's storage response arrived. */
  at: number;
  popup: Page;
}

/**
 * Click an opener link, wait for the popup, and return its main response from the
 * storage host. The popup first loads the SPA's `/student/documents/open`, which asks
 * the platform for a fresh URL and replaces itself with it.
 */
export async function openInPopup(
  context: BrowserContext,
  trigger: Locator,
  storageOrigin: string,
): Promise<OpenedDocument> {
  const arrived = new Promise<Response>((resolve) => {
    const onResponse = (response: Response) => {
      if (response.url().startsWith(storageOrigin) && response.request().isNavigationRequest()) {
        context.off('response', onResponse);
        resolve(response);
      }
    };
    context.on('response', onResponse);
  });
  const [popup] = await Promise.all([context.waitForEvent('page', { timeout: 30_000 }), trigger.click()]);
  const response = await Promise.race([
    arrived,
    new Promise<never>((_, reject) =>
      setTimeout(() => reject(new Error('the popup never reached the storage host')), 45_000),
    ),
  ]);
  return {
    url: response.url(),
    status: response.status(),
    contentType: (response.headers()['content-type'] || '').toLowerCase(),
    at: Date.now(),
    popup,
  };
}

/**
 * A control that hands the browser a document: it may open a tab on the storage URL or
 * start a download of it. Returns what the storage host answered either way.
 */
export async function openOrDownload(
  context: BrowserContext,
  page: Page,
  trigger: Locator,
  storageOrigin: string,
): Promise<{ url: string; status: number; contentType: string }> {
  const answered = new Promise<Response>((resolve) => {
    const onResponse = (response: Response) => {
      if (response.url().startsWith(storageOrigin)) {
        context.off('response', onResponse);
        resolve(response);
      }
    };
    context.on('response', onResponse);
  });
  await trigger.click();
  const response = await Promise.race([
    answered,
    new Promise<never>((_, reject) =>
      setTimeout(() => reject(new Error('no response from the storage host after the control was used')), 90_000),
    ),
  ]);
  void page;
  return {
    url: response.url(),
    status: response.status(),
    contentType: (response.headers()['content-type'] || '').toLowerCase(),
  };
}
