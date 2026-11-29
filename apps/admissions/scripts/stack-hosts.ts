/**
 * What counts as "inside the stack" for a local build and a harness run
 * (platform-simplification task 3.7, Requirement 1.11).
 *
 * Pure and dependency-free, with no `import.meta`, so it loads both from Bun
 * (`scripts/check-local-build-hosts.ts`) and from Playwright's TypeScript loader
 * (`apps/admissions/tests/harness-e2e/harness-fixtures.ts`). Stack hosts:
 * localhost, 127.0.0.1, [::1], *.localhost, and the compose service names minio,
 * mailpit and adapters. A literal IP address outside loopback is an outside host.
 *
 * One run may add exact host names through `HARNESS_EXTRA_STACK_HOSTS` (comma-separated):
 * a run against a production-shaped stack whose browser reaches it under production host
 * names, each mapped to a loopback port by `HARNESS_HOST_RESOLVER_MAP`
 * (`tests/harness-e2e/helpers/host-resolver.ts`). Exact names only: no wildcard, and a
 * subdomain of a listed name is not listed. Unset in the harness and in CI.
 */

const STACK_NAMES = new Set(['localhost', '127.0.0.1', '[::1]', '::1', 'minio', 'mailpit', 'adapters'])

function normalise(host: string): string {
  return host.trim().toLowerCase().replace(/\.$/, '')
}

/** The exact names `HARNESS_EXTRA_STACK_HOSTS` adds for this run (empty when unset). */
export function extraStackHosts(raw: string = process.env.HARNESS_EXTRA_STACK_HOSTS ?? ''): Set<string> {
  return new Set(raw.split(',').map(normalise).filter(Boolean))
}

/** True when `host` (a URL hostname, brackets allowed on IPv6) belongs to the stack. */
export function isStackHost(host: string): boolean {
  const name = normalise(host)
  if (STACK_NAMES.has(name)) return true
  if (extraStackHosts().has(name)) return true
  return name.endsWith('.localhost')
}

/** Schemes that reach the network. A browser-internal URL (`chrome://`, `chrome-extension://`,
 * the built-in PDF viewer) names no host on the network, so it is never an outside host. */
const NETWORK_SCHEMES = new Set(['http:', 'https:', 'ws:', 'wss:'])

/** The hostname a `href`/`src`/request URL points at, or null when it names no network host
 * (relative, `data:`, `blob:`, `#`, browser-internal schemes). */
export function hostOf(value: string): string | null {
  const v = value.trim()
  if (!v || v.startsWith('#')) return null
  const candidate = v.startsWith('//') ? `http:${v}` : v
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(candidate)) return null // relative path or data:/blob:/mailto:
  try {
    const url = new URL(candidate)
    if (!NETWORK_SCHEMES.has(url.protocol)) return null
    return url.hostname // IPv6 keeps its brackets
  } catch {
    return null
  }
}
