/**
 * Make a host name outside the stack unresolvable in the browser (platform-
 * simplification task 3.7, Requirement 1.11, design §1 "Name resolution").
 *
 * Every harness Playwright configuration launches Chromium with this rule. A host
 * name outside the stack then fails name resolution inside the browser, so a
 * subresource request, a navigation, a popup and a form post all fail before any
 * packet leaves the machine. It registers no Playwright route, so the HTTP cache
 * stays on (a route would turn interception on for every request and the cache off).
 *
 * Two limits, stated rather than hidden. A literal IP address outside loopback is
 * never resolved, so this rule cannot stop it; the outside-host gate in
 * `harness-fixtures.ts` detects it instead. And that these EXCLUDE patterns keep
 * every harness host reachable on a CI runner is Unverified until the first gate
 * run there; a host it cannot reach is added here and recorded.
 *
 * A run against a production-shaped stack (the deploy rehearsal of the
 * finish-2026-11-21 run, and later the journey against a new server's edge) can put
 * MAP rules in front of that rule through `HARNESS_HOST_RESOLVER_MAP`: comma-separated
 * `host=127.0.0.1:port` (or `host=[::1]:port`) pairs. The browser then reaches a
 * production host name on a loopback port, with the URL, the Host header and the TLS
 * server name unchanged. Only loopback targets are accepted, so the variable can never
 * send the browser to another machine, and each mapped name still fails the
 * outside-host gate unless `HARNESS_EXTRA_STACK_HOSTS` lists it
 * (`scripts/stack-hosts.ts`). Unset in the harness and in CI, where the rule is exactly
 * the one below.
 *
 * Spec A task 6.3's run against a production host can also let exact names resolve
 * through the system resolver, after that rule, with `HARNESS_HOST_RESOLVER_PASS`
 * (`hostResolverPassRules`, fixall F1.8): the production app, API and object-storage
 * hosts are on other machines, which a loopback map cannot reach without a tunnel.
 */
const BASE_RULES = 'MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE *.localhost, EXCLUDE 127.0.0.1, EXCLUDE [::1]';

const HOST = /^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$/i;
const LOOPBACK_TARGET = /^(127\.0\.0\.1|\[::1\]):([0-9]{1,5})$/;

/** The MAP rules `HARNESS_HOST_RESOLVER_MAP` asks for, in order. Throws on anything else. */
export function hostResolverMapRules(raw: string = process.env.HARNESS_HOST_RESOLVER_MAP ?? ''): string[] {
  return raw
    .split(',')
    .map((pair) => pair.trim())
    .filter(Boolean)
    .map((pair) => {
      const [host = '', target = '', ...rest] = pair.split('=').map((part) => part.trim());
      const port = LOOPBACK_TARGET.exec(target)?.[2];
      if (rest.length > 0 || !HOST.test(host) || !port || Number(port) < 1 || Number(port) > 65535) {
        throw new Error(
          `HARNESS_HOST_RESOLVER_MAP: expected host=127.0.0.1:port or host=[::1]:port, got ${JSON.stringify(pair)}`,
        );
      }
      return `MAP ${host.toLowerCase()} ${target}`;
    });
}

const IPV4 = /^[0-9]+(\.[0-9]+){3}$/;

/**
 * The EXCLUDE rules `HARNESS_HOST_RESOLVER_PASS` asks for: comma-separated exact host
 * names that the system resolver answers instead of the NOTFOUND rule (fixall F1.8).
 * Spec A task 6.3's run against a production host needs it, because the browser must
 * reach that host's app, API and object storage (for example an R2 endpoint), which a
 * loopback map cannot reach without a tunnel. Exact names only: no wildcard, no address,
 * and each name still fails the outside-host gate unless `HARNESS_EXTRA_STACK_HOSTS`
 * lists it. Unset in the harness and in CI, where the rule is exactly `BASE_RULES`.
 */
export function hostResolverPassRules(raw: string = process.env.HARNESS_HOST_RESOLVER_PASS ?? ''): string[] {
  return raw
    .split(',')
    .map((host) => host.trim())
    .filter(Boolean)
    .map((host) => {
      if (!HOST.test(host) || IPV4.test(host)) {
        throw new Error(`HARNESS_HOST_RESOLVER_PASS: expected exact host names, got ${JSON.stringify(host)}`);
      }
      return `EXCLUDE ${host.toLowerCase()}`;
    });
}

export const HOST_RESOLVER_RULES = [...hostResolverMapRules(), BASE_RULES, ...hostResolverPassRules()].join(', ');

export const HOST_RESOLVER_ARG = `--host-resolver-rules=${HOST_RESOLVER_RULES}`;

/** For a Playwright config's top-level `use`. */
export const harnessLaunchOptions = { args: [HOST_RESOLVER_ARG] };
