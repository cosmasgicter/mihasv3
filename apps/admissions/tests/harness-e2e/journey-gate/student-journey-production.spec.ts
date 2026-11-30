/**
 * Spec A task 6.3: the student journey once against a production host (fixall F1.8).
 *
 * The same steps as the journey gate (`studentJourney.ts`), with three differences, each
 * because production is not the harness:
 *
 *   - Links live as long as the server signs them for: `JOURNEY_LINK_LIFETIME_SECONDS`,
 *     900 by default (production's `S3_SIGNED_URL_TTL_SECONDS` default). Step 7 checks
 *     that lifetime on every signed URL, and step 8 waits it out before it checks that
 *     the old link is refused and View still works (about 16 minutes at 900 s). At most
 *     1320 s: the run's whole budget must fit inside the student's 30-minute access token,
 *     which nothing renews before step 11 (`MAX_LINK_LIFETIME_SECONDS`, fixall F1-R2-3).
 *     For the same reason the machine that runs it must not sleep during the wait.
 *   - Storage is outside the stack: `HARNESS_STORAGE_ORIGIN` names it (for example the
 *     R2 endpoint), and the run lists its host in `HARNESS_EXTRA_STACK_HOSTS`. The browser
 *     reaches it through the system resolver when `HARNESS_HOST_RESOLVER_PASS` lists it,
 *     or through a loopback port when `HARNESS_HOST_RESOLVER_MAP` maps it.
 *   - Nothing resets the rate-limit counters (the gate clears them through Redis, which a
 *     production run must not touch), and the school, intake, application-number prefix
 *     and deciding staff account come from the environment: a dedicated test institution
 *     and accounts agreed with the owner (`productionJourneyOptions`).
 *
 * Run with `playwright.journey-production.config.ts`; never part of the journey gate or
 * the broad matrix. The procedure, the variables and the clean-up of the records it
 * creates are in `docs/runbooks/new-server-deploy.md`, section 7.
 */
import { test } from './gate-fixtures';
import { journeyTimeoutMs, productionJourneyOptions, runStudentJourney } from './studentJourney';

const options = productionJourneyOptions();

test('Spec A 6.3: a student registers, uploads, reopens a document after its link expires, submits, and opens the slip and the letter', async ({
  page,
  context,
  gate,
  browser,
  watchContext,
}, testInfo) => {
  // The gate's budget, plus the wait for the first link to expire and a minute of margin;
  // no more than the 30-minute access token step 1 receives (MAX_LINK_LIFETIME_SECONDS).
  test.setTimeout(journeyTimeoutMs(options.linkLifetimeSeconds));
  console.log(
    `[journey-production] link lifetime ${options.linkLifetimeSeconds} s; school ${JSON.stringify(options.school.name)}; ` +
      `the records this run creates belong to a student under @${options.emailDomain}`,
  );
  await runStudentJourney({ page, context, gate, browser, watchContext }, testInfo, options);
});
