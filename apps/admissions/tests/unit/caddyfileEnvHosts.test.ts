/**
 * The production Caddyfile names every host through the environment (fixall F1.6,
 * decided 2026-11-30 under the owner's full approval).
 *
 * The three site addresses come from `{$APP_HOST}`, `{$API_HOST}` and `{$JOBS_HOST}`,
 * and the API origin each Content-Security-Policy's `connect-src` allows is
 * `https://{$API_HOST}`, so a host-name change is an `.env` change, not a Caddyfile
 * change. Caddy substitutes `{$VAR}` when it reads the file, inside quoted header
 * values too (checked with `caddy adapt` in the F1 rehearsal). Tenant white-label
 * domains are out of scope: the file serves only these three sites.
 */
import fs from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'

const CADDYFILE = fs.readFileSync(path.resolve(__dirname, '../../Caddyfile'), 'utf-8')

/** Site blocks: a line that opens a block at column 0, other than the global options block. */
function siteAddresses(source: string): string[] {
  return source
    .split('\n')
    .filter((line) => /^\S.*\{\s*$/.test(line) && !/^\{\s*$/.test(line))
    .map((line) => line.replace(/\s*\{\s*$/, '').trim())
}

function connectSources(source: string): string[][] {
  return [...source.matchAll(/Content-Security-Policy "([^"]+)"/g)].map((match) => {
    const directive = match[1]
      .split(';')
      .map((part) => part.trim())
      .find((part) => part.startsWith('connect-src '))
    return directive ? directive.split(/\s+/).slice(1) : []
  })
}

describe('production Caddyfile hosts come from the environment', () => {
  it('serves exactly the three env-named sites', () => {
    expect(siteAddresses(CADDYFILE)).toEqual(['{$APP_HOST}', '{$API_HOST}', '{$JOBS_HOST}'])
  })

  it('allows the API origin in each CSP through API_HOST, never a literal API host', () => {
    const sources = connectSources(CADDYFILE)
    expect(sources).toHaveLength(2)
    for (const allowed of sources) {
      expect(allowed).toContain('https://{$API_HOST}')
      expect(allowed.filter((origin) => /^https:\/\/api\.(?!lenco\.co$|sandbox\.lenco\.co$)/.test(origin))).toEqual([])
    }
  })
})
