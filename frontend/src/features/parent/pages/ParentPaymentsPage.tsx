import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { AsyncBoundary, DefaultEmptyState, RowSkeleton } from '../../../components/AsyncBoundary'
import { Can } from '../../../components/Can'
import { Card } from '../../../components/Card'
import { inputClass } from '../../../components/Field'
import { PageHeader } from '../../../components/PageHeader'
import { PaymentHistoryPanel } from '../../payment/components/PaymentHistoryPanel'
import { PayOnlineAction } from '../../student/components/PayOnlineAction'
import type { Student } from '../../student/api/student'
import { useChildPayments, useMyChildren } from '../hooks/useParent'

// The parent's counterpart of a student's My payments: the same history
// and the same Pay online window, for one child at a time. With several
// children a dropdown picks whose fees are shown; the choice lives in the
// URL (?child=) so a refresh or shared link keeps it.
export function ParentPaymentsPage() {
  const { data, isPending, isError, error, refetch } = useMyChildren()

  return (
    <div className="min-h-screen bg-gray-50 px-4 py-8">
      <div className="mx-auto max-w-2xl">
        <PageHeader title="Payments" motif="ground" />
        <AsyncBoundary
          isPending={isPending}
          isError={isError}
          error={error}
          data={data}
          onRetry={() => void refetch()}
          skeleton={<RowSkeleton rows={4} />}
          isEmpty={(d) => d.length === 0}
          empty={
            <DefaultEmptyState message="No children linked to your account yet — contact the academy office." />
          }
        >
          {(children) => <ChildPayments children={children} />}
        </AsyncBoundary>
      </div>
    </div>
  )
}

function childName(child: Student) {
  return `${child.person.first_name} ${child.person.last_name}`.trim()
}

function ChildPayments({ children }: { children: Student[] }) {
  const [searchParams, setSearchParams] = useSearchParams()
  const requested = searchParams.get('child')
  const child = children.find((c) => c.id === requested) ?? children[0]

  function selectChild(id: string) {
    setSearchParams({ child: id }, { replace: true })
  }

  return (
    <div className="space-y-4">
      {children.length > 1 ? (
        <div>
          <label htmlFor="child" className="mb-1 block text-sm font-medium text-gray-700">
            Child
          </label>
          <select
            id="child"
            className={inputClass}
            value={child.id}
            onChange={(e) => selectChild(e.target.value)}
          >
            {children.map((c) => (
              <option key={c.id} value={c.id}>
                {childName(c)} · {c.student_code}
              </option>
            ))}
          </select>
        </div>
      ) : (
        <p className="text-sm text-gray-600">
          <span className="font-medium text-gray-900">{childName(child)}</span> ·{' '}
          {child.student_code}
        </p>
      )}

      {/* key: a different child is a fresh history + Pay online state. */}
      <ChildPaymentsCard key={child.id} childId={child.id} />
    </div>
  )
}

export function ChildPaymentsCard({ childId }: { childId: string }) {
  const [year, setYear] = useState<number | undefined>()
  const { data, isPending, isError, error, refetch, isPlaceholderData } = useChildPayments(
    childId,
    year,
  )

  return (
    <Card>
      <AsyncBoundary
        isPending={isPending}
        isError={isError}
        error={error}
        data={data}
        onRetry={() => void refetch()}
        skeleton={<RowSkeleton rows={4} />}
      >
        {(d) => (
          <PaymentHistoryPanel
            data={d}
            onYearChange={setYear}
            isLoadingYear={isPlaceholderData}
            currentMonthAction={
              <Can module="payment_self" verb="add">
                <PayOnlineAction key={childId} childId={childId} />
              </Can>
            }
          />
        )}
      </AsyncBoundary>
    </Card>
  )
}
