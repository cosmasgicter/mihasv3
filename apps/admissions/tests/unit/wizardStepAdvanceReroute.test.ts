/**
 * Spec B task 6.5 (decided 2026-11-29 under the owner's full approval): the
 * personal step's Continue repairs a draft the server holds without all four
 * canonical ids, by sending the one reroute command, and sends nothing for a
 * draft that already holds them. Submission refuses a draft without them
 * (ASSIGNMENT_REQUIRED), so this is how a legacy draft becomes submittable.
 *
 * The controller's `applyDraftSelectionChange` is `persistedSelectionFromRecord`
 * → `resolveSelectionChangeIntent` → `applicationService.changeSelection`, with a
 * rejection turned into `resolveSelectionChangeRecovery`. The double below is that
 * composition over a spy for the network call, and the last case reads the
 * controller to keep the two the same.
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useWizardStepAdvance } from '@/pages/student/applicationWizard/hooks/wizard/useWizardStepAdvance'
import {
  persistedSelectionFromRecord,
  resolveSelectionChangeIntent,
  resolveSelectionChangeRecovery,
  type TargetSelection,
} from '@/pages/student/applicationWizard/lib/selectionChange'
import { getStepIndexByKey } from '@/pages/student/applicationWizard/steps/config'

const PERSONAL = getStepIndexByKey('personal')
const PROGRAMME = { id: 'prog-b', label: 'Diploma in Pharmacy', institutionLabel: 'Example School' }
const INTAKE = { id: 'intake-b', name: 'July 2027', label: 'July 2027' }

const FULL_RECORD = {
  id: 'app-1',
  status: 'draft',
  application_number: 'APP-20270101-ABCDEFGH',
  program_id: PROGRAMME.id,
  intake_id: INTAKE.id,
  program_offering_id: 'off-b',
  institution_id: 'inst-1',
  program: PROGRAMME.label,
  intake: INTAKE.name,
  assignment_version: 1,
}
const LEGACY_RECORD = {
  ...FULL_RECORD,
  program_id: null,
  intake_id: null,
  program_offering_id: null,
  institution_id: null,
}
const PARTIAL_RECORD = { ...FULL_RECORD, program_offering_id: null, institution_id: null }

const FORM = {
  full_name: 'Test Applicant',
  date_of_birth: '2000-01-01',
  sex: 'Female',
  phone: '+260970000001',
  email: 'applicant@example.test',
  residence_town: 'Lusaka',
  program: PROGRAMME.id,
  intake: INTAKE.id,
  nrc_number: '123456/78/9',
}

function setup(record: Record<string, unknown>, changeSelection: (id: string, body: unknown) => Promise<unknown>) {
  const applyDraftSelectionChange = vi.fn(
    async ({ applicationId, persisted, target }: {
      applicationId: string
      persisted: Record<string, unknown> | null | undefined
      target: TargetSelection
    }) => {
      const intent = resolveSelectionChangeIntent({ persisted: persistedSelectionFromRecord(persisted), target })
      if (intent.kind === 'noop') return { ok: true as const, changed: false }
      try {
        await changeSelection(applicationId, { programId: intent.programId, intakeId: intent.intakeId })
        return { ok: true as const, changed: true }
      } catch (error) {
        return {
          ok: false as const,
          recovery: resolveSelectionChangeRecovery(error, {
            programName: target.programName,
            intakeName: target.intakeName,
          }),
        }
      }
    },
  )
  const params = {
    applicationId: 'app-1',
    currentStepConfig: { id: 3, key: 'personal' },
    currentStepIndex: PERSONAL,
    watch: vi.fn(() => FORM),
    programIds: [PROGRAMME.id],
    intakeIds: [INTAKE.id],
    selectedProgram: PROGRAMME.id,
    selectedProgramDetails: undefined,
    selectedGradesRef: { current: [] },
    eligibilityCheck: null,
    resultSlipFile: null,
    extraKycFile: null,
    uploadedFiles: {},
    uploading: false,
    paymentStatus: null,
    assignmentPreviewFetching: false,
    assignmentResolved: true,
    assignmentPreviewError: null,
    requiredDocuments: { contract: null, blocking: [], uploading: false },
    queryClient: { invalidateQueries: vi.fn() },
    draftMachine: { flush: vi.fn(async () => null), getSnapshot: () => ({ pending: false, applicationId: 'app-1' }) },
    saveDraft: vi.fn(async (options?: { syncServer?: boolean; requireServer?: boolean }) =>
      options?.requireServer ? record : null,
    ),
    applyDraftSelectionChange,
    resolveProgramIdentity: vi.fn(() => PROGRAMME),
    resolveIntakeIdentity: vi.fn(() => INTAKE),
    deriveInstitutionLabel: vi.fn(() => 'Example School'),
    normalizeSelectedGrades: (grades: unknown[]) => grades,
    clearStaleApplicationReference: vi.fn(),
    goToStep: vi.fn(),
    setSelectedGrades: vi.fn(),
    setSubmittedApplication: vi.fn(),
    setLoading: vi.fn(),
    setError: vi.fn(),
    showError: vi.fn(),
    showWarning: vi.fn(),
  }
  const { result } = renderHook(() => useWizardStepAdvance(params as never))
  return {
    params,
    applyDraftSelectionChange,
    next: () => act(async () => {
      await result.current.handleNextStep()
    }),
  }
}

beforeEach(() => vi.clearAllMocks())

describe('personal step Continue and the draft assignment (Spec B 6.5)', () => {
  it('repairs a legacy draft with matching labels by sending the reroute once, then advances', async () => {
    const changeSelection = vi.fn(async () => FULL_RECORD)
    const { params, applyDraftSelectionChange, next } = setup(LEGACY_RECORD, changeSelection)

    await next()

    expect(applyDraftSelectionChange).toHaveBeenCalledTimes(1)
    expect(applyDraftSelectionChange.mock.calls[0][0].persisted).toBe(LEGACY_RECORD)
    expect(changeSelection).toHaveBeenCalledTimes(1)
    expect(changeSelection).toHaveBeenCalledWith('app-1', { programId: PROGRAMME.id, intakeId: INTAKE.id })
    expect(params.goToStep).toHaveBeenCalledWith(PERSONAL + 1)
  })

  it('repairs a partially assigned draft (programme and intake ids, no offering)', async () => {
    const changeSelection = vi.fn(async () => FULL_RECORD)
    const { params, next } = setup(PARTIAL_RECORD, changeSelection)

    await next()

    expect(changeSelection).toHaveBeenCalledTimes(1)
    expect(params.goToStep).toHaveBeenCalledWith(PERSONAL + 1)
  })

  it('sends no reroute for a draft that already holds all four ids', async () => {
    const changeSelection = vi.fn(async () => FULL_RECORD)
    const { params, next } = setup(FULL_RECORD, changeSelection)

    await next()

    expect(changeSelection).not.toHaveBeenCalled()
    expect(params.goToStep).toHaveBeenCalledWith(PERSONAL + 1)
  })

  it('shows the existing recovery message at this step when no school can be assigned', async () => {
    const rejection = { status: 400, data: { code: 'NO_ELIGIBLE_OFFERING' } }
    const changeSelection = vi.fn(async () => {
      throw rejection
    })
    const { params, next } = setup(LEGACY_RECORD, changeSelection)

    await next()

    const expected = resolveSelectionChangeRecovery(rejection, {
      programName: PROGRAMME.label,
      intakeName: INTAKE.name,
    }).message
    expect(expected).toContain('We could not find a school offering')
    expect(params.setError).toHaveBeenCalledWith(expected)
    expect(params.showWarning).toHaveBeenCalledWith(expected)
    expect(params.goToStep).not.toHaveBeenCalled()
  })
})

describe('where the reroute is sent from', () => {
  const read = (rel: string) => readFileSync(resolve(__dirname, '../../src/pages/student/applicationWizard', rel), 'utf8')

  it('the controller reads the persisted selection from the server record before deciding', () => {
    const controller = read('hooks/useWizardController.ts')
    expect(controller).toContain('persisted: persistedSelectionFromRecord(persisted)')
    expect(controller).toMatch(/if \(intent\.kind === 'noop'\) return \{ ok: true, changed: false \}[\s\S]{0,200}applicationService\.changeSelection\(/)
  })

  it('only the step transition calls it, never autosave or draft persistence', () => {
    expect(read('hooks/wizard/useWizardStepAdvance.ts')).toContain('await applyDraftSelectionChange({')
    for (const rel of [
      'hooks/wizard/useWizardDraftPersistence.ts',
      'lib/draftAutosave.ts',
      'hooks/wizard/useWizardSubmission.ts',
      'hooks/wizard/useWizardAssignment.ts',
    ]) {
      expect(read(rel), rel).not.toContain('applyDraftSelectionChange(')
      expect(read(rel), rel).not.toContain('changeSelection(')
    }
  })
})
