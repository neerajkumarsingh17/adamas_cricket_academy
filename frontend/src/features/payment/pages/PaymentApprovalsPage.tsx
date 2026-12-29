import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ApiError } from "../../../api/client";
import {
  AsyncBoundary,
  DefaultEmptyState,
  RowSkeleton,
} from "../../../components/AsyncBoundary";
import { Button } from "../../../components/Button";
import { Card } from "../../../components/Card";
import { Field, inputClass } from "../../../components/Field";
import { LoadMore } from "../../../components/LoadMore";
import { PageHeader } from "../../../components/PageHeader";
import { Pill } from "../../../components/Pill";
import { formatDate, formatMonth, formatRupees } from "../../../lib/dates";
import type { Payment } from "../api/payment";
import { PaymentDocumentActions } from "../components/PaymentDocumentActions";
import {
  type ApprovalFilters,
  useApprovalPayments,
  useSettlePayment,
} from "../hooks/usePayments";

// Payment approvals — Administration / Academy Head (whoever holds
// payment:approve) check each payment against the bank statement and
// approve it. A payment has a Receipt from the moment it's recorded; the
// Invoice is issued only on approval (POST /payments/{id}/settle/), and
// only then can the student/parent download it.

const MODE_LABEL: Record<string, string> = {
  gateway: "Online (gateway)",
  upi: "UPI",
  cash: "Cash",
  cheque: "Cheque",
  online_transfer: "Bank transfer",
};

function todayIso() {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

function ApproveButton({ payment }: { payment: Payment }) {
  const settle = useSettlePayment();
  const [confirming, setConfirming] = useState(false);

  if (confirming) {
    return (
      <div className="flex flex-col gap-1">
        <span className="text-xs text-gray-600">
          Matched {formatRupees(payment.amount)} in the bank statement?
        </span>
        <div className="flex gap-1">
          <Button
            disabled={settle.isPending}
            onClick={() =>
              settle.mutate(payment.id, {
                onSuccess: () => setConfirming(false),
              })
            }
          >
            {settle.isPending ? "Approving…" : "Yes, approve"}
          </Button>
          <Button variant="ghost" onClick={() => setConfirming(false)}>
            Cancel
          </Button>
        </div>
        {settle.isError && (
          <span className="text-xs text-red-600">
            {settle.error instanceof ApiError
              ? settle.error.message
              : "Could not approve."}
          </span>
        )}
      </div>
    );
  }
  return (
    <Button variant="secondary" onClick={() => setConfirming(true)}>
      Approve
    </Button>
  );
}

function ApprovalRow({ payment }: { payment: Payment }) {
  const approved = payment.status === "settled";
  return (
    <tr className="border-b border-gray-100 align-top">
      <td className="py-3 pr-3 text-sm text-gray-700 whitespace-nowrap">
        {formatDate(payment.payment_date)}
      </td>
      <td className="py-3 pr-3 text-sm">
        <p className="font-medium text-gray-900">{payment.person_name}</p>
        <p className="text-xs text-gray-500">
          {payment.payment_type_label}
          {payment.billing_period
            ? ` · ${formatMonth(payment.billing_period)}`
            : ""}
        </p>
      </td>
      <td className="py-3 pr-3 text-sm font-medium text-gray-900 whitespace-nowrap">
        {formatRupees(payment.amount)}
      </td>
      <td className="py-3 pr-3 text-sm text-gray-700">
        <p>{MODE_LABEL[payment.payment_mode] ?? payment.payment_mode}</p>
        {payment.reference_no && (
          <p className="break-all font-mono text-xs text-gray-500">
            {payment.reference_no}
          </p>
        )}
      </td>
      <td className="py-3 pr-3 text-sm">
        {payment.status === "void" ? (
          <Pill label="void" />
        ) : approved ? (
          <div>
            <Pill label="Approved" tone="success" />
            {payment.settled_by_name && (
              <p className="mt-1 text-xs text-gray-500">
                by {payment.settled_by_name}
              </p>
            )}
          </div>
        ) : (
          <Pill label="Awaiting approval" tone="warning" />
        )}
      </td>
      <td className="py-3 pr-3">
        <PaymentDocumentActions
          paymentId={payment.id}
          confirmationNo={payment.confirmation_no}
          invoiceNo={payment.invoice_no ?? null}
        />
      </td>
      <td className="py-3">
        {payment.status === "confirmed" && <ApproveButton payment={payment} />}
      </td>
    </tr>
  );
}

export function PaymentApprovalsPage() {
  // Filters live in the URL, so a refresh or shared link keeps them.
  const [params, setParams] = useSearchParams();
  const today = todayIso();
  const filters: ApprovalFilters = {
    status: (params.get("status") as ApprovalFilters["status"]) ?? "confirmed",
    dateFrom: params.get("from") ?? today,
    dateTo: params.get("to") ?? today,
    paymentMode: params.get("mode") ?? "",
  };
  // `status` absent = default "awaiting approval"; "all" = no filter.
  if (params.get("status") === "all") filters.status = "";

  function update(
    next: Partial<Record<"status" | "from" | "to" | "mode", string>>,
  ) {
    const merged = new URLSearchParams(params);
    for (const [key, value] of Object.entries(next)) merged.set(key, value);
    setParams(merged, { replace: true });
  }

  const query = useApprovalPayments(filters);
  const { data, isPending, isError, error, refetch } = query;
  const rows = data?.results ?? [];
  const pendingShown = rows.filter((p) => p.status === "confirmed");
  const pendingTotal = pendingShown.reduce(
    (sum, p) => sum + Number(p.amount),
    0,
  );

  const statusTabs: { value: string; label: string }[] = [
    { value: "confirmed", label: "Awaiting approval" },
    { value: "settled", label: "Approved" },
    { value: "all", label: "All" },
  ];
  const activeTab = params.get("status") ?? "confirmed";

  return (
    <div className="min-h-screen bg-gray-50 px-4 py-8">
      <div className="mx-auto max-w-6xl space-y-4">
        <PageHeader
          title="Payment approvals"
          motif="ground"
          subtitle="Check each payment against the bank statement, then approve it. The invoice is issued on approval — until then the payer has the receipt only."
        />

        <Card>
          <div className="flex flex-col gap-4 p-4 lg:flex-row lg:items-end lg:justify-between">
            <div
              role="tablist"
              aria-label="Approval status"
              className="flex flex-wrap gap-1"
            >
              {statusTabs.map((tab) => (
                <button
                  key={tab.value}
                  type="button"
                  role="tab"
                  aria-selected={activeTab === tab.value}
                  onClick={() => update({ status: tab.value })}
                  className={`min-h-[40px] rounded-md px-3 text-sm font-medium transition-colors ${
                    activeTab === tab.value
                      ? "bg-brand-600 text-white"
                      : "border border-gray-300 bg-white text-gray-700 hover:bg-gray-50"
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <Field label="From">
                <input
                  type="date"
                  className={inputClass}
                  value={filters.dateFrom}
                  max={filters.dateTo || undefined}
                  onChange={(e) => update({ from: e.target.value })}
                />
              </Field>
              <Field label="To">
                <input
                  type="date"
                  className={inputClass}
                  value={filters.dateTo}
                  min={filters.dateFrom || undefined}
                  onChange={(e) => update({ to: e.target.value })}
                />
              </Field>
              <Field label="Mode">
                <select
                  className={inputClass}
                  value={filters.paymentMode}
                  onChange={(e) => update({ mode: e.target.value })}
                >
                  <option value="">All modes</option>
                  {Object.entries(MODE_LABEL).map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </select>
              </Field>
              <div className="flex items-end">
                <Button
                  variant="ghost"
                  onClick={() =>
                    update({
                      from: today,
                      to: today,
                      mode: "",
                      status: "confirmed",
                    })
                  }
                >
                  Today
                </Button>
              </div>
            </div>
          </div>
          {pendingShown.length > 0 && (
            <p className="border-t border-gray-100 px-4 py-2 text-xs text-amber-800">
              {pendingShown.length} payment
              {pendingShown.length === 1 ? "" : "s"} awaiting approval in this
              list · {formatRupees(pendingTotal)}
              {query.hasNextPage ? " (load more to see the rest)" : ""}
            </p>
          )}
        </Card>

        <Card>
          <AsyncBoundary
            isPending={isPending}
            isError={isError}
            error={error}
            data={data}
            onRetry={() => void refetch()}
            skeleton={<RowSkeleton />}
            isEmpty={(d) => d.results.length === 0}
            empty={
              <DefaultEmptyState message="No payments for these filters." />
            }
          >
            {(d) => (
              <div className="overflow-x-auto p-4">
                <table className="w-full min-w-[820px] text-left text-sm">
                  <thead>
                    <tr className="border-b border-gray-200 text-xs uppercase text-gray-500">
                      <th className="py-2 pr-3">Paid on</th>
                      <th className="py-2 pr-3">Student / payer</th>
                      <th className="py-2 pr-3">Amount</th>
                      <th className="py-2 pr-3">Mode / reference</th>
                      <th className="py-2 pr-3">Status</th>
                      <th className="py-2 pr-3">Document</th>
                      <th className="py-2" />
                    </tr>
                  </thead>
                  <tbody>
                    {d.results.map((payment) => (
                      <ApprovalRow key={payment.id} payment={payment} />
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </AsyncBoundary>
          <div className="px-4 pb-4">
            <LoadMore query={query} noun="payments" />
          </div>
        </Card>
      </div>
    </div>
  );
}
