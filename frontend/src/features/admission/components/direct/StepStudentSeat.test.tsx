import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { AdmissionIntakeInput, DirectAdmissionBootstrap } from '../../api/admission'
import { StepStudentSeat } from './StepStudentSeat'

const branch = (id: string, name: string, extra: object = {}) => ({
  id,
  code: id,
  name,
  location_name: '',
  address: '',
  contact_number: '',
  description: '',
  active_from: '2026-04-01',
  is_active: true,
  is_default: false,
  ...extra,
})

const bootstrap = {
  branches: [
    branch('au', 'AU', { is_default: true, location_name: 'Adamas Knowledge City, Barasat' }),
    branch('sl', 'Salt Lake'),
  ],
  online_payment: null,
  season: null,
  age_categories: [],
  fee_heads: [],
  consent_types: [],
  document_types_by_stage: { at_admission: [], before_first_session: [], profile_completion: [] },
} as unknown as DirectAdmissionBootstrap

function renderStep(intake: AdmissionIntakeInput, onField = vi.fn()) {
  render(
    <StepStudentSeat
      intake={intake}
      onField={onField}
      bootstrap={bootstrap}
      ageCategoryName={null}
    />,
  )
  return onField
}

describe('Direct admission — student & seat step', () => {
  afterEach(cleanup)

  it('offers the open branches, with the chosen one selected', () => {
    renderStep({ branch: 'au' })

    const select = screen.getByLabelText('Branch') as HTMLSelectElement
    expect([...select.options].map((o) => o.textContent)).toEqual([
      'Select a branch',
      'AU — Adamas Knowledge City, Barasat',
      'Salt Lake',
    ])
    expect(select.value).toBe('au')
  })

  it('saves the branch the desk picks', () => {
    const onField = renderStep({ branch: 'au' })

    fireEvent.change(screen.getByLabelText('Branch'), { target: { value: 'sl' } })

    expect(onField).toHaveBeenCalledWith('branch', 'sl')
  })

  it('treats student mobile as required, not optional', () => {
    renderStep({})

    // The label also wraps the hint text, so match its start.
    expect(screen.getByLabelText(/^Student mobile/)).toBeTruthy()
    expect(screen.queryByText(/optional/i, { selector: 'label' })).toBeNull()
  })

  it('accepts the same mobile for student and guardian', () => {
    renderStep({ student_mobile: '+919800000001', guardian_mobile: '+919800000001' })

    expect(screen.queryByText(/must be different from the guardian/i)).toBeNull()
  })
})
