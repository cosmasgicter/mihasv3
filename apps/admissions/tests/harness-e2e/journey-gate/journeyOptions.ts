/**
 * What the student journey takes as settings (fixall F1.8), kept free of Playwright
 * imports so it unit-tests under vitest. `studentJourney.ts` runs the journey with them:
 * the journey gate with the harness's (`GATE_JOURNEY`), Spec A task 6.3's production
 * run with `productionJourneyOptions()`.
 */

export interface JourneySchool {
  /** The assigned school's display name, which step 2 confirms. */
  name: string;
  /** The intake option the student picks in step 2. */
  intakeOption: RegExp;
  /** The programme option the student picks; the first one listed when unset. */
  programmeOption?: RegExp;
  /** How the school's application numbers start ("Application #<prefix>…"). */
  applicationPrefix: string;
  /** A staff account that may review and approve this school's applications (step 13). */
  staffEmail: string;
  staffPassword: string;
}

export interface JourneyOptions {
  /** The signed-URL lifetime the stack issues, in seconds (`S3_SIGNED_URL_TTL_SECONDS`). */
  linkLifetimeSeconds: number;
  school: JourneySchool;
  /** The domain of the student address step 1 registers. */
  emailDomain?: string;
}

/** Production's signed-URL lifetime (`S3_SIGNED_URL_TTL_SECONDS` default). */
export const PRODUCTION_LINK_LIFETIME_SECONDS = 900;

/** The time the journey needs beyond its link-lifetime wait (the gate's own budget). */
export const JOURNEY_BASE_TIMEOUT_MS = 420_000;

/** The margin the production run's timeout adds to its link-lifetime wait. */
export const LINK_WAIT_MARGIN_SECONDS = 60;

/**
 * The student's access token lasts 30 minutes (`SIMPLE_JWT["ACCESS_TOKEN_LIFETIME"]` in
 * `backend/config/settings/base.py`, also the access cookie's max-age), and nothing renews
 * the one step 1's registration issues before step 11 restores the session. Once it lapses,
 * the notification bell's next poll answers 401, and the harness gate fails the run on it.
 */
export const ACCESS_TOKEN_LIFETIME_SECONDS = 1800;

/**
 * The longest link lifetime the production run accepts (fixall F1-R2-3): at this lifetime
 * its whole time budget, `journeyTimeoutMs`, fits inside the access token's 30 minutes, so
 * the token step 1 receives outlives every request the run makes before step 11.
 */
export const MAX_LINK_LIFETIME_SECONDS =
  ACCESS_TOKEN_LIFETIME_SECONDS - JOURNEY_BASE_TIMEOUT_MS / 1000 - LINK_WAIT_MARGIN_SECONDS;

/** The production run's test timeout: the gate's budget, the link-lifetime wait and the margin. */
export function journeyTimeoutMs(linkLifetimeSeconds: number): number {
  return JOURNEY_BASE_TIMEOUT_MS + (linkLifetimeSeconds + LINK_WAIT_MARGIN_SECONDS) * 1000;
}

export function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/** One required variable of the production run, or a clear error naming it. */
function required(env: NodeJS.ProcessEnv, name: string): string {
  const value = env[name]?.trim();
  if (!value) {
    throw new Error(
      `${name} is not set. The production journey (Spec A task 6.3) names its school, intake and staff account ` +
        'explicitly: see docs/runbooks/new-server-deploy.md, section 7.',
    );
  }
  return value;
}

/**
 * The production run's options, from the environment. Nothing defaults to a harness
 * tenant: Spec A task 6.3 uses a dedicated test institution and accounts agreed with the
 * owner, so the school, intake, prefix and staff account must be named.
 *
 *   JOURNEY_LINK_LIFETIME_SECONDS  the server's signed-URL lifetime, from 10 to
 *                                  MAX_LINK_LIFETIME_SECONDS (1320); default 900, production's
 *   JOURNEY_SCHOOL_NAME            the test institution's display name (step 2)
 *   JOURNEY_INTAKE_OPTION          the intake's option text, matched as written (step 2)
 *   JOURNEY_PROGRAMME_OPTION       the programme's option text; the first listed when unset
 *   JOURNEY_APPLICATION_PREFIX     how its application numbers start (steps 11 and 13)
 *   JOURNEY_STAFF_EMAIL, JOURNEY_STAFF_PASSWORD   a staff account that may approve there (step 13)
 *   JOURNEY_EMAIL_DOMAIN           the domain of the student address; default example.com
 */
export function productionJourneyOptions(env: NodeJS.ProcessEnv = process.env): JourneyOptions {
  const rawLifetime = env.JOURNEY_LINK_LIFETIME_SECONDS?.trim() || String(PRODUCTION_LINK_LIFETIME_SECONDS);
  const lifetime = Number(rawLifetime);
  if (!/^[0-9]+$/.test(rawLifetime) || lifetime < 10 || lifetime > 3600) {
    throw new Error(
      'JOURNEY_LINK_LIFETIME_SECONDS must be a whole number from 10 to 3600, the range of the server\'s ' +
        `S3_SIGNED_URL_TTL_SECONDS (got ${JSON.stringify(rawLifetime)})`,
    );
  }
  if (lifetime > MAX_LINK_LIFETIME_SECONDS) {
    throw new Error(
      `JOURNEY_LINK_LIFETIME_SECONDS is ${lifetime}, above ${MAX_LINK_LIFETIME_SECONDS}: step 8 would wait past the ` +
        `student's ${ACCESS_TOKEN_LIFETIME_SECONDS / 60}-minute access token, and the notification poll's 401 fails ` +
        'the run. Run it against a server whose S3_SIGNED_URL_TTL_SECONDS is at most ' +
        `${MAX_LINK_LIFETIME_SECONDS} (docs/runbooks/new-server-deploy.md, section 7).`,
    );
  }
  const programme = env.JOURNEY_PROGRAMME_OPTION?.trim();
  return {
    linkLifetimeSeconds: lifetime,
    emailDomain: env.JOURNEY_EMAIL_DOMAIN?.trim() || 'example.com',
    school: {
      name: required(env, 'JOURNEY_SCHOOL_NAME'),
      intakeOption: new RegExp(escapeRegExp(required(env, 'JOURNEY_INTAKE_OPTION'))),
      programmeOption: programme ? new RegExp(escapeRegExp(programme)) : undefined,
      applicationPrefix: required(env, 'JOURNEY_APPLICATION_PREFIX'),
      staffEmail: required(env, 'JOURNEY_STAFF_EMAIL'),
      staffPassword: required(env, 'JOURNEY_STAFF_PASSWORD'),
    },
  };
}
