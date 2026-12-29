import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const calls: string[] = []
const request = vi.fn(async (path: string) => {
  calls.push(path)
  if (path.startsWith('/documents/presign/')) return { upload_url: 'https://s3.test/put', s3_key: 'k' }
  if (path.startsWith('/documents/confirm/')) return { id: 'doc-1', document_type: 'type-1', status: 'submitted' }
  if (path.startsWith('/documents/')) return { next: null, previous: null, results: [] }
  return {}
})
vi.mock('../../../../api/client', () => ({
  request: (path: string) => request(path),
  requestBlob: vi.fn(),
  ApiError: class ApiError extends Error {},
}))

const { StepDocuments } = await import('./StepDocuments')

const bootstrap = {
  online_payment: null,
  season: null,
  age_categories: [],
  fee_heads: [],
  consent_types: [],
  document_types_by_stage: {
    at_admission: [{ id: 'type-1', code: 'birth_certificate', name: 'Birth Certificate' }],
    before_first_session: [],
    profile_completion: [],
  },
}

describe('Direct admission — documents step upload', () => {
  beforeEach(() => {
    calls.length = 0
    globalThis.fetch = vi.fn(async () => new Response(null, { status: 200 })) as typeof fetch
  })

  it('selecting a file runs presign -> S3 PUT -> confirm', async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <StepDocuments
          admissionId="adm-1"
          admission={null}
          // eslint-disable-next-line @typescript-eslint/no-explicit-any
          bootstrap={bootstrap as any}
          onVerifyPayment={() => {}}
          verifyingPayment={false}
        />
      </QueryClientProvider>,
    )

    const button = await screen.findByRole('button', { name: 'Upload' })
    const input = button.parentElement!.querySelector('input[type="file"]') as HTMLInputElement
    const file = new File(['%PDF-1.4'], 'birth.pdf', { type: 'application/pdf' })
    fireEvent.change(input, { target: { files: [file] } })

    await waitFor(() => expect(calls).toContain('/documents/confirm/'))
    expect(calls.filter((c) => !c.startsWith('/documents/?'))).toEqual([
      '/documents/presign/',
      '/documents/confirm/',
    ])
    expect(globalThis.fetch).toHaveBeenCalledWith('https://s3.test/put', expect.anything())
  })
})
