/**
 * fixall F2.10 (finding W2-R1-8): every wizard step's fieldset carries `min-w-0`.
 *
 * A fieldset's default `min-inline-size: min-content` makes it grow to its widest
 * child instead of keeping to the card's column, which is how the Education step
 * overflowed at 390 px (Spec B 22.5). Commit `244d52968` (Spec B 22.5, 2026-11-21)
 * gave the fieldsets of BasicKycStep, PaymentStep, SubmitStep and ProgramStep the same
 * `min-w-0` the Education step's two have; nothing pinned it until this test. jsdom
 * lays nothing out, so this reads the steps' source.
 */
import { readdirSync, readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const STEPS = resolve(process.cwd(), 'src/pages/student/applicationWizard/steps')
const NAMED_BY_W2_R1_8 = ['BasicKycStep.tsx', 'PaymentStep.tsx', 'SubmitStep.tsx', 'ProgramStep.tsx']

function fieldsetTags(file: string): string[] {
  return Array.from(readFileSync(join(STEPS, file), 'utf8').matchAll(/<fieldset\b[^>]*>/g), (match) => match[0])
}

const stepFiles = readdirSync(STEPS).filter((name) => name.endsWith('.tsx'))

describe('wizard step fieldsets keep to their column (fixall F2.10)', () => {
  it('finds the four steps W2-R1-8 named, each with a fieldset', () => {
    for (const file of NAMED_BY_W2_R1_8) {
      expect(stepFiles, file).toContain(file)
      expect(fieldsetTags(file).length, `${file} has a fieldset`).toBeGreaterThan(0)
    }
  })

  it.each(stepFiles)('%s: every fieldset has min-w-0', (file) => {
    for (const tag of fieldsetTags(file)) {
      expect(tag, `${file}: ${tag}`).toMatch(/\bmin-w-0\b/)
    }
  })
})
