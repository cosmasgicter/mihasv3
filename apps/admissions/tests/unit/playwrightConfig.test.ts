import { afterEach, describe, expect, it, vi } from 'vitest';

const ORIGINAL_BASE_URL = process.env.PLAYWRIGHT_BASE_URL;

afterEach(() => {
  if (ORIGINAL_BASE_URL === undefined) {
    delete process.env.PLAYWRIGHT_BASE_URL;
  } else {
    process.env.PLAYWRIGHT_BASE_URL = ORIGINAL_BASE_URL;
  }
  vi.resetModules();
});

describe('playwright config', () => {
  it('uses the configured localhost default when no override is provided', async () => {
    delete process.env.PLAYWRIGHT_BASE_URL;
    vi.resetModules();

    const { default: config } = await import('../../playwright.config');

    expect(config.use?.baseURL).toBe('http://localhost:5173');
  });

  it('allows the base URL to be overridden for local QA', async () => {
    process.env.PLAYWRIGHT_BASE_URL = 'http://localhost:5175';
    vi.resetModules();

    const { default: config } = await import('../../playwright.config');

    expect(config.use?.baseURL).toBe('http://localhost:5175');
  });
});

// Task 3.7 (R1.11): every harness configuration launches Chromium with the rule that
// makes an outside host name unresolvable, and none of them opts out per project.
describe('harness playwright configs resolve no outside host', () => {
  const ARG =
    '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE *.localhost, EXCLUDE 127.0.0.1, EXCLUDE [::1]';
  const CONFIGS = [
    '../../playwright.harness.config',
    '../../playwright.harness.13-2.config',
    '../../playwright.harness.13-3.config',
    '../../playwright.harness.13-6-L5-L6.config',
    '../../playwright.journey-gate.config',
  ];

  it('the shared argument is the rule of design §1', async () => {
    const { HOST_RESOLVER_ARG } = await import('../harness-e2e/helpers/host-resolver');
    expect(HOST_RESOLVER_ARG).toBe(ARG);
  });

  // A run against a production-shaped stack maps named hosts onto loopback ports in front
  // of the rule (finish-2026-11-21 W5); only loopback targets are accepted.
  it('HARNESS_HOST_RESOLVER_MAP adds loopback MAP rules, and nothing when unset', async () => {
    const { hostResolverMapRules } = await import('../harness-e2e/helpers/host-resolver');
    expect(hostResolverMapRules('')).toEqual([]);
    expect(hostResolverMapRules('apply.beanola.com=127.0.0.1:18443, API.beanola.com=[::1]:18443')).toEqual([
      'MAP apply.beanola.com 127.0.0.1:18443',
      'MAP api.beanola.com [::1]:18443',
    ]);
  });

  it.each([
    'apply.beanola.com=10.0.0.5:443',
    'apply.beanola.com=example.org:443',
    'apply.beanola.com=127.0.0.1',
    'apply.beanola.com=127.0.0.1:0',
    'apply.beanola.com=127.0.0.1:70000',
    '*=127.0.0.1:18443',
    '*.beanola.com=127.0.0.1:18443',
    'apply.beanola.com=127.0.0.1:18443=x',
    'apply.beanola.com 127.0.0.1:18443',
  ])('HARNESS_HOST_RESOLVER_MAP refuses %s', async (raw) => {
    const { hostResolverMapRules } = await import('../harness-e2e/helpers/host-resolver');
    expect(() => hostResolverMapRules(raw)).toThrow(/HARNESS_HOST_RESOLVER_MAP/);
  });

  // Spec A task 6.3's production run lets named hosts resolve through the system resolver
  // (fixall F1.8); exact names only, after the NOTFOUND rule.
  it('HARNESS_HOST_RESOLVER_PASS adds exact EXCLUDE rules, and nothing when unset', async () => {
    const { hostResolverPassRules } = await import('../harness-e2e/helpers/host-resolver');
    expect(hostResolverPassRules('')).toEqual([]);
    expect(hostResolverPassRules(' , ')).toEqual([]);
    expect(hostResolverPassRules('apply.beanola.com, ACCOUNT.r2.cloudflarestorage.com')).toEqual([
      'EXCLUDE apply.beanola.com',
      'EXCLUDE account.r2.cloudflarestorage.com',
    ]);
  });

  it.each(['*', '*.beanola.com', '10.0.0.5', 'apply.beanola.com:443', 'https://apply.beanola.com', 'localhost x'])(
    'HARNESS_HOST_RESOLVER_PASS refuses %s',
    async (raw) => {
      const { hostResolverPassRules } = await import('../harness-e2e/helpers/host-resolver');
      expect(() => hostResolverPassRules(raw)).toThrow(/HARNESS_HOST_RESOLVER_PASS/);
    },
  );

  it.each(CONFIGS)('%s sets the argument and no project replaces it', async (specifier) => {
    vi.resetModules();
    const { default: config } = await import(/* @vite-ignore */ specifier);
    expect(config.use?.launchOptions?.args).toContain(ARG);
    for (const project of config.projects ?? []) {
      const own = project.use?.launchOptions;
      if (own !== undefined) expect(own.args ?? []).toContain(ARG);
    }
  });

  it('registers no route-based interception in the shared fixtures', async () => {
    // A route turns interception on for every request and the HTTP cache off in every harness run.
    const { readFileSync } = await import('node:fs');
    const { resolve } = await import('node:path');
    const source = readFileSync(resolve(__dirname, '../harness-e2e/harness-fixtures.ts'), 'utf8');
    expect(source).not.toMatch(/\.route(?:FromHAR)?\s*\(/);
  });
});

// Spec A task 6.3's production journey (fixall F1.8): its own config, which needs a named
// origin, runs only the production spec, keeps the resolver rule and verifies TLS.
describe('the production journey config', () => {
  const ARG =
    '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE *.localhost, EXCLUDE 127.0.0.1, EXCLUDE [::1]';
  const NAMES = ['JOURNEY_GATE_ORIGIN', 'JOURNEY_IGNORE_HTTPS_ERRORS'] as const;
  const saved = Object.fromEntries(NAMES.map((name) => [name, process.env[name]]));
  afterEach(() => {
    for (const name of NAMES) {
      if (saved[name] === undefined) delete process.env[name];
      else process.env[name] = saved[name];
    }
  });

  it('refuses to load without an app origin', async () => {
    delete process.env.PLAYWRIGHT_BASE_URL;
    delete process.env.JOURNEY_GATE_ORIGIN;
    vi.resetModules();
    await expect(import('../../playwright.journey-production.config')).rejects.toThrow(/JOURNEY_GATE_ORIGIN/);
  });

  it('runs only the production spec, once, with the resolver rule and TLS verified', async () => {
    delete process.env.PLAYWRIGHT_BASE_URL;
    delete process.env.JOURNEY_IGNORE_HTTPS_ERRORS;
    process.env.JOURNEY_GATE_ORIGIN = 'https://apply.example.test/';
    vi.resetModules();
    const { default: config } = await import('../../playwright.journey-production.config');
    expect(config.use?.baseURL).toBe('https://apply.example.test');
    expect(config.use?.launchOptions?.args).toContain(ARG);
    expect(config.use?.ignoreHTTPSErrors).toBe(false);
    expect([config.retries, config.workers]).toEqual([0, 1]);
    const match = config.testMatch as RegExp;
    expect(match.test('tests/harness-e2e/journey-gate/student-journey-production.spec.ts')).toBe(true);
    expect(match.test('tests/harness-e2e/journey-gate/student-journey-gate.spec.ts')).toBe(false);
    for (const project of config.projects ?? []) expect(project.use?.launchOptions).toBeUndefined();
  });

  it('the journey gate never picks up the production spec', async () => {
    vi.resetModules();
    const { default: config } = await import('../../playwright.journey-gate.config');
    for (const project of config.projects ?? []) {
      const match = project.testMatch as RegExp;
      expect(match.test('tests/harness-e2e/journey-gate/student-journey-production.spec.ts')).toBe(false);
    }
  });
});

describe('productionJourneyOptions', () => {
  const ENV = {
    JOURNEY_SCHOOL_NAME: 'Rehearsal Test College',
    JOURNEY_INTAKE_OPTION: 'RTC January 2027 (test)',
    JOURNEY_APPLICATION_PREFIX: 'RTC',
    JOURNEY_STAFF_EMAIL: 'decider@example.test',
    JOURNEY_STAFF_PASSWORD: 'synthetic-password',
  };

  it('defaults the link lifetime to production\'s 900 s and matches option text as written', async () => {
    const { productionJourneyOptions } = await import('../harness-e2e/journey-gate/journeyOptions');
    const options = productionJourneyOptions(ENV);
    expect(options.linkLifetimeSeconds).toBe(900);
    expect(options.emailDomain).toBe('example.com');
    expect(options.school.intakeOption.test('RTC January 2027 (test)')).toBe(true);
    expect(options.school.intakeOption.test('RTC January 2027 test')).toBe(false);
    expect(options.school.programmeOption).toBeUndefined();
    expect(productionJourneyOptions({ ...ENV, JOURNEY_LINK_LIFETIME_SECONDS: '20' }).linkLifetimeSeconds).toBe(20);
  });

  it.each(Object.keys(ENV))('refuses to run without %s', async (name) => {
    const { productionJourneyOptions } = await import('../harness-e2e/journey-gate/journeyOptions');
    const env: Record<string, string> = { ...ENV };
    delete env[name];
    expect(() => productionJourneyOptions(env)).toThrow(new RegExp(name));
  });

  it.each(['9', '3601', '15m', '-1', '900.5'])('refuses the link lifetime %s', async (raw) => {
    const { productionJourneyOptions } = await import('../harness-e2e/journey-gate/journeyOptions');
    expect(() => productionJourneyOptions({ ...ENV, JOURNEY_LINK_LIFETIME_SECONDS: raw })).toThrow(
      /JOURNEY_LINK_LIFETIME_SECONDS/,
    );
  });

  // fixall F1-R2-3: the access token step 1 receives lasts 30 minutes and nothing renews it
  // before step 11, so step 8's wait must end well inside it; past it, the notification
  // poll's 401 fails the run on the harness gate (the 2026-11-30 rehearsal, after a suspend).
  it.each(['1321', '1800', '3600'])('refuses a link lifetime the access token would not outlive: %s', async (raw) => {
    const { productionJourneyOptions } = await import('../harness-e2e/journey-gate/journeyOptions');
    expect(() => productionJourneyOptions({ ...ENV, JOURNEY_LINK_LIFETIME_SECONDS: raw })).toThrow(
      /JOURNEY_LINK_LIFETIME_SECONDS is \d+, above 1320: .*access token/,
    );
  });

  it('accepts 1320 s, at which the whole run fits inside the access token', async () => {
    const options = await import('../harness-e2e/journey-gate/journeyOptions');
    expect(options.productionJourneyOptions({ ...ENV, JOURNEY_LINK_LIFETIME_SECONDS: '1320' }).linkLifetimeSeconds).toBe(1320);
    expect(options.MAX_LINK_LIFETIME_SECONDS).toBe(1320);
    const tokenMs = options.ACCESS_TOKEN_LIFETIME_SECONDS * 1000;
    expect(options.journeyTimeoutMs(options.MAX_LINK_LIFETIME_SECONDS)).toBeLessThanOrEqual(tokenMs);
    expect(options.journeyTimeoutMs(options.MAX_LINK_LIFETIME_SECONDS + 1)).toBeGreaterThan(tokenMs);
    expect(options.journeyTimeoutMs(900)).toBe(options.JOURNEY_BASE_TIMEOUT_MS + 960_000);
  });

  it("mirrors the backend's access-token lifetime", async () => {
    const { ACCESS_TOKEN_LIFETIME_SECONDS } = await import('../harness-e2e/journey-gate/journeyOptions');
    const { readFileSync } = await import('node:fs');
    const { resolve } = await import('node:path');
    const settings = readFileSync(resolve(__dirname, '../../../../backend/config/settings/base.py'), 'utf8');
    const lifetime = /"ACCESS_TOKEN_LIFETIME":\s*timedelta\(minutes=(\d+)\)/.exec(settings);
    expect(lifetime, 'SIMPLE_JWT["ACCESS_TOKEN_LIFETIME"] in backend/config/settings/base.py').not.toBeNull();
    expect(Number(lifetime![1]) * 60).toBe(ACCESS_TOKEN_LIFETIME_SECONDS);
  });
});
