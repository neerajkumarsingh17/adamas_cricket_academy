import { useRef, useState } from 'react'
import { ApiError } from '../../../api/client'
import { FilePreviewModal } from '../../../components/FilePreviewModal'
import { formatDate } from '../../../lib/dates'
import { documentApi, type Document } from '../api/document'
import { useMyDocuments, useUploadDocument } from '../hooks/useDocuments'

const STATUS: Record<string, { label: string; className: string }> = {
  verified: { label: 'Verified', className: 'bg-green-100 text-green-800' },
  submitted: { label: 'Under review', className: 'bg-blue-100 text-blue-700' },
  pending: { label: 'Under review', className: 'bg-blue-100 text-blue-700' },
  rejected: { label: 'Rejected', className: 'bg-red-100 text-red-700' },
  expired: { label: 'Expired', className: 'bg-amber-100 text-amber-800' },
}

const buttonClass =
  'inline-flex min-h-[40px] items-center justify-center rounded-md border px-3 py-1.5 text-sm font-medium transition-colors disabled:opacity-50'

function ViewButton({ document }: { document: Document }) {
  const [loading, setLoading] = useState(false)
  const [url, setUrl] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)

  return (
    <>
      <button
        type="button"
        disabled={loading}
        onClick={async () => {
          setLoading(true)
          setFailed(false)
          try {
            setUrl((await documentApi.downloadUrl(document.id)).download_url)
          } catch {
            setFailed(true)
          } finally {
            setLoading(false)
          }
        }}
        className={`${buttonClass} border-gray-300 text-gray-700 hover:bg-gray-50`}
      >
        {loading ? 'Opening…' : 'View'}
      </button>
      {failed && <span className="text-xs text-red-600">Couldn’t open the file.</span>}
      {url && (
        <FilePreviewModal
          title={document.original_filename}
          src={url}
          kind={document.mime_type.startsWith('image/') ? 'image' : 'pdf'}
          onClose={() => setUrl(null)}
        />
      )}
    </>
  )
}

function ReuploadButton({ document }: { document: Document }) {
  const upload = useUploadDocument()
  const inputRef = useRef<HTMLInputElement>(null)

  return (
    <div className="flex flex-col items-end gap-1">
      <input
        ref={inputRef}
        type="file"
        accept="application/pdf,image/jpeg,image/png,image/webp"
        className="hidden"
        onChange={(e) => {
          const file = e.target.files?.[0]
          if (file) {
            upload.mutate({
              file,
              documentTypeId: document.document_type,
              ownerType: document.owner_type,
              ownerId: document.owner_object_id,
            })
          }
          e.target.value = ''
        }}
      />
      <button
        type="button"
        onClick={() => inputRef.current?.click()}
        disabled={upload.isPending}
        className={`${buttonClass} border-brand-300 bg-brand-50 text-brand-700 hover:bg-brand-100`}
      >
        {upload.isPending ? 'Uploading…' : 'Re-upload'}
      </button>
      {upload.isError && (
        <span className="max-w-[16rem] text-right text-xs text-red-600">
          {upload.error instanceof ApiError ? upload.error.message : 'Upload failed.'} PDF, JPG, PNG
          or WEBP only.
        </span>
      )}
    </div>
  )
}

function DocumentItem({ document }: { document: Document }) {
  const status = STATUS[document.status] ?? STATUS.submitted
  const locked = document.status === 'verified'

  return (
    <li className="flex flex-col gap-3 py-3 sm:flex-row sm:items-center sm:justify-between">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <p className="text-sm font-medium text-gray-900">{document.document_type_name}</p>
          <span
            className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ${status.className}`}
          >
            {status.label}
          </span>
        </div>
        <p className="mt-0.5 truncate text-xs text-gray-500">
          {document.original_filename} · uploaded {formatDate(document.created_at)}
          {locked && document.verified_at && ` · verified ${formatDate(document.verified_at)}`}
        </p>
        {document.status === 'rejected' && document.rejection_reason && (
          <p className="mt-1 text-xs text-red-700">Reason: {document.rejection_reason}</p>
        )}
        {locked && (
          <p className="mt-1 text-xs text-gray-500">
            Verified documents can’t be changed. Contact the academy office if something is wrong.
          </p>
        )}
      </div>
      <div className="flex shrink-0 items-start gap-2 sm:justify-end">
        <ViewButton document={document} />
        {!locked && <ReuploadButton document={document} />}
      </div>
    </li>
  )
}

export function MyDocumentsCard() {
  const { data, isPending, isError, refetch } = useMyDocuments()
  const documents = data?.results ?? []
  const needsAction = documents.filter((d) => d.status === 'rejected' || d.status === 'expired')

  return (
    <section className="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-sm font-semibold text-gray-900">My documents</h2>
        {documents.length > 0 && (
          <p className="text-xs text-gray-500">
            {documents.filter((d) => d.status === 'verified').length} of {documents.length} verified
          </p>
        )}
      </div>

      {needsAction.length > 0 && (
        <p className="mt-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
          {needsAction.length === 1 ? '1 document needs' : `${needsAction.length} documents need`} a
          new upload.
        </p>
      )}

      {isPending ? (
        <div className="mt-3 space-y-2">
          {Array.from({ length: 3 }).map((_, i) => (
            <div key={i} className="h-12 animate-pulse rounded-md bg-gray-100" />
          ))}
        </div>
      ) : isError ? (
        <div className="mt-3 text-sm text-red-700">
          Couldn’t load your documents.{' '}
          <button type="button" onClick={() => void refetch()} className="font-medium underline">
            Try again
          </button>
        </div>
      ) : documents.length === 0 ? (
        <p className="mt-3 text-sm text-gray-500">You haven’t uploaded any documents yet.</p>
      ) : (
        <ul className="mt-1 divide-y divide-gray-100">
          {documents.map((document) => (
            <DocumentItem key={document.id} document={document} />
          ))}
        </ul>
      )}
    </section>
  )
}
