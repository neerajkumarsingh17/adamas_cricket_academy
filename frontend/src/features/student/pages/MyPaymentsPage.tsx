import { useState } from 'react'
import { AsyncBoundary, RowSkeleton } from '../../../components/AsyncBoundary'
import { Card } from '../../../components/Card'
import { PageHeader } from '../../../components/PageHeader'
import { PaymentHistoryPanel } from '../../payment/components/PaymentHistoryPanel'
import { Can } from '../../../components/Can'
import { PayOnlineAction } from '../components/PayOnlineAction'
import { useMyPayments } from '../hooks/useStudents'

// GET /students/me/payments/ — the self-service view AppShell.tsx's own
// nav comment anticipated ("Student/Parent hold own-scope view on
// payment for their own future self-service history, not [the staff
// /payments screen]"). Not StudentProfilePage: that page is also how
// staff view any *other* student's profile, and "me" always resolves to
// the logged-in user regardless of which student's id is in the URL —
// embedding this there would show the wrong person's payments the
// moment staff opened it.
export function MyPaymentsPage() {
  const [year, setYear] = useState<number | undefined>()
  const { data, isPending, isError, error, refetch, isPlaceholderData } = useMyPayments(year)

  return (
    <div className="min-h-screen bg-gray-50 px-4 py-8">
      <div className="mx-auto max-w-2xl">
        <PageHeader title="My payments" motif="ground" />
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
                  d.current_month?.status === 'due' ? (
                    <Can module="payment_self" verb="add">
                      <PayOnlineAction />
                    </Can>
                  ) : undefined
                }
              />
            )}
          </AsyncBoundary>
        </Card>
      </div>
    </div>
  )
}
