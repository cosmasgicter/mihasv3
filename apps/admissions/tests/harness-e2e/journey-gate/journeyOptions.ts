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
 *   JOURNEY_LINK_LIFETIME_SECONDS  the server's signed-URL lifetime; default 900, production's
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
