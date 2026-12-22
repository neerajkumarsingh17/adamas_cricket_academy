import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { ApiError } from '../../../api/client'
import { Button } from '../../../components/Button'
import { formatMonth, formatRupees } from '../../../lib/dates'
import { openGatewayCheckout } from '../../../lib/paymentGateways'
import { studentApi } from '../api/student'
import { usePayOnlineQuote } from '../hooks/useStudents'

// "Pay online" for this month's fee on My payments — online only, through
// the academy's payment gateway. The amount comes from the server (the
// branch fee chart); the gateway's signed confirmation records the month
// and issues the invoice, which then shows in the history below.
export function PayOnlineAction() {
  const queryClient = useQueryClient()
  const quote = usePayOnlineQuote()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [paid, setPaid] = useState<string | null>(null)

  if (quote.isPending || quote.isError || !quote.data) return null
  const q = quote.data

  if (paid) {
    return (
      <p role="status" className="rounded-md bg-green-50 px-3 py-2 text-sm text-green-800">
        {paid}
      </p>
    )
  }

  if (!q.available) {
    // "Already paid" is already said by the status pill; anything else
    // (no fee set up, gateway off) is worth a line.
    return q.reason && q.reason !== 'This month is already paid.' ? (
      <p className="text-xs text-gray-500">{q.reason}</p>
    ) : null
  }

  async function pay() {
    setBusy(true)
    setError(null)
    try {
      const started = await studentApi.payOnlineStart()
      const result = await openGatewayCheckout(started.checkout.gateway, started.checkout.options)
      await studentApi.payOnlineConfirm(started.online_payment.id, result.payload)
      setPaid(
        `${formatRupees(q.amount)} received for ${formatMonth(q.billing_period)}. Your receipt and invoice are below.`,
      )
      await queryClient.invalidateQueries({ queryKey: ['students', 'me', 'payments'] })
    } catch (e) {
      setError(
        e instanceof ApiError || e instanceof Error
          ? e.message
          : 'The payment could not be completed. Please try again.',
      )
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex flex-col gap-2 border-t border-gray-200 pt-3 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <p className="text-sm font-semibold text-gray-900">{formatRupees(q.amount)}</p>
        <p className="text-xs text-gray-500">
          {q.payment_type_label} · pay securely online{q.gateway_label && ` via ${q.gateway_label}`}
        </p>
      </div>
      <Button onClick={() => void pay()} disabled={busy} className="w-full sm:w-auto">
        {busy ? 'Waiting for payment…' : `Pay ${formatRupees(q.amount)} online`}
      </Button>
      {error && (
        <p role="alert" className="text-xs text-red-600 sm:basis-full">
          {error}
        </p>
      )}
    </div>
  )
}
