/**
 * The student journey gate (SJR task 4.2, design R9-b, clauses 2.31, 2.43-2.45, 3.11).
 *
 * One mobile (390x844) journey on the harness stack with the limiter ON, a private
 * bucket, 20-second signed URLs and a 1 Mbit/s uplink. It fails the run when Submit
 * sends nothing, a stored document cannot be reopened, an unsigned storage URL is
 * served, any page or popup sees a 429 or a 5xx, the console shows an error, or the
 * throttle was not actually applied.
 *
 * The staff decision and the acceptance letter are step 13 (SJR task 5.5), added to
 * this same spec: the steps are `test.step` blocks over shared state, in order.
 *
 * The steps live in `studentJourney.ts` (fixall F1.8), which Spec A task 6.3's
 * production variant (`student-journey-production.spec.ts`) runs with production's
 * settings. This spec runs them with the harness's: `GATE_JOURNEY`.
 */
import { test } from './gate-fixtures';
import { resetRateLimitCounters } from '../helpers/ops';
import { GATE_JOURNEY, JOURNEY_BASE_TIMEOUT_MS, runStudentJourney } from './studentJourney';

test.beforeAll(async () => {
  await resetRateLimitCounters();
});

test('student registers, uploads, reopens a document after expiry, submits and downloads the slip', async ({
  page,
  context,
  gate,
  browser,
  watchContext,
}, testInfo) => {
  test.setTimeout(JOURNEY_BASE_TIMEOUT_MS);
  await runStudentJourney({ page, context, gate, browser, watchContext }, testInfo, GATE_JOURNEY);
});
