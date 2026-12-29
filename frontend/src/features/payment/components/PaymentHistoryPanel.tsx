import type { ReactNode } from "react";
import { Pill } from "../../../components/Pill";
import { formatDate, formatMonth, formatRupees } from "../../../lib/dates";
import type { PaymentHistoryResponse } from "../api/payment";
import { PaymentDocumentActions } from "./PaymentDocumentActions";

// The self-service payment history — current month's status first, then
// one year of month-by-month history at a time (the current year until
// another is picked), each row with its receipt (and invoice, once
// settled) available to view/download. Shared by MyPaymentsPage (student)
// and ParentChildDetailPage (parent, per child) so this rendering exists
// in one place, not two.
export function PaymentHistoryPanel({
  data,
  onYearChange,
  isLoadingYear = false,
  currentMonthAction,
}: {
  data: PaymentHistoryResponse;
  /** Omit to hide the year picker. */
  onYearChange?: (year: number) => void;
  /** True while another year is loading; the current rows stay visible. */
  isLoadingYear?: boolean;
  /** Shown beside this month's status, e.g. the student's "Pay online". */
  currentMonthAction?: ReactNode;
}) {
  const count = data.history.length;

  return (
    <div className="space-y-5">
      {data.current_month && (
        <div className="rounded-md border border-gray-200 bg-gray-50 p-3">
          <div className="flex items-center justify-between gap-3">
            <div>
              <p className="text-xs text-gray-500">This month</p>
              <p className="text-sm font-medium text-gray-900">
                {formatMonth(data.current_month.billing_period)}
              </p>
            </div>
            <Pill label={data.current_month.status} />
          </div>
          {currentMonthAction && (
            <div className="mt-3">{currentMonthAction}</div>
          )}
        </div>
      )}

      <section aria-labelledby="payment-history-heading">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2
              id="payment-history-heading"
              className="text-sm font-semibold text-gray-900"
            >
              Payment history
            </h2>
            <p className="text-xs text-gray-500" aria-live="polite">
              {isLoadingYear
                ? `Loading ${data.year}…`
                : `${count} ${count === 1 ? "payment" : "payments"} in ${data.year}`}
            </p>
          </div>
          {onYearChange && data.years.length > 1 && (
            <label className="flex items-center gap-2 text-sm text-gray-700">
              <span>Year</span>
              <select
                className="rounded-md border border-gray-300 bg-white px-2 py-1.5 text-sm focus:border-brand-500 focus:outline-none focus:ring-1 focus:ring-brand-500"
                value={data.year}
                onChange={(e) => onYearChange(Number(e.target.value))}
              >
                {data.years.map((y) => (
                  <option key={y} value={y}>
                    {y}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>

        <div
          className={
            isLoadingYear ? "opacity-60 transition-opacity" : undefined
          }
        >
          {count === 0 ? (
            <p className="rounded-lg border border-dashed border-gray-300 p-6 text-center text-sm text-gray-500">
              No payments in {data.year}.
            </p>
          ) : (
            <ul className="divide-y divide-gray-100">
              {data.history.map((payment) => (
                <li key={payment.id} className="py-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <p className="text-sm font-medium text-gray-900">
                        {payment.payment_type_label}
                        {payment.billing_period &&
                          ` · ${formatMonth(payment.billing_period)}`}
                      </p>
                      <p className="text-xs text-gray-500">
                        {formatRupees(payment.amount)} · Paid{" "}
                        {formatDate(payment.payment_date)}
                      </p>
                    </div>
                    <Pill label={payment.status} />
                  </div>
                  <div className="mt-2">
                    <PaymentDocumentActions
                      paymentId={payment.id}
                      confirmationNo={payment.confirmation_no}
                      invoiceNo={payment.invoice_no ?? null}
                    />
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>
    </div>
  );
}
