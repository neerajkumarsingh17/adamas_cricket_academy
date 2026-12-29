import { useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { ApiError } from "../../../api/client";
import { Button } from "../../../components/Button";
import { formatMonth, formatRupees } from "../../../lib/dates";
import { openGatewayCheckout } from "../../../lib/paymentGateways";
import { parentApi } from "../../parent/api/parent";
import { studentApi } from "../api/student";
import { usePayOnlineQuote } from "../hooks/useStudents";

// "Pay online" on My payments — online only, through the academy's
// payment gateway. The student picks this month and/or up to 12 months
// ahead, one at a time or several together, and pays them in one go. The
// server decides the price (branch fee chart × months); once the gateway
// confirms, each month is recorded with its own invoice in the history.

const SHORT_MONTHS = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
];

function shortMonth(iso: string) {
  const [year, month] = iso.slice(0, 7).split("-");
  return { month: SHORT_MONTHS[Number(month) - 1], year };
}

// "December 2026" · "Jan 2027 – Apr 2027" when consecutive · otherwise a
// list ("Dec 2026, Jan 2027, Mar 2027") so a skipped month isn't implied.
function monthRange(months: string[]) {
  if (months.length === 1) return formatMonth(months[0]);
  const index = (iso: string) =>
    Number(iso.slice(0, 4)) * 12 + Number(iso.slice(5, 7));
  const consecutive = months.every(
    (m, i) => i === 0 || index(m) === index(months[i - 1]) + 1,
  );
  const short = (iso: string) => {
    const { month, year } = shortMonth(iso);
    return `${month} ${year}`;
  };
  return consecutive
    ? `${short(months[0])} – ${short(months[months.length - 1])}`
    : months.map(short).join(", ");
}

// `childId` set = a parent paying for that child (ParentPaymentsPage,
// ParentChildDetailPage) — same window, the child's months and fee. Render
// it with `key={childId}` so switching child resets the selection.
export function PayOnlineAction({ childId }: { childId?: string } = {}) {
  const queryClient = useQueryClient();
  const quote = usePayOnlineQuote(childId);
  // How many unpaid months, counted from the earliest, are selected.
  // Months are paid strictly in order, so a selection is always "the next
  // N unpaid months" — never a pick-and-mix. Null = not touched yet.
  const [count, setCount] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [paid, setPaid] = useState<string | null>(null);

  const unpaid = useMemo(
    () =>
      (quote.data?.months ?? [])
        .filter((m) => m.status !== "paid")
        .map((m) => m.billing_period),
    [quote.data],
  );

  if (quote.isPending || quote.isError || !quote.data) return null;
  const q = quote.data;

  if (!q.available) {
    return q.reason ? (
      <p className="text-xs text-gray-500">{q.reason}</p>
    ) : null;
  }

  // Until the student touches anything: everything overdue plus this
  // month if unpaid — what brings them up to date.
  const now = new Date();
  const thisMonth = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  const upToDateCount = unpaid.filter((m) => m.slice(0, 7) <= thisMonth).length;
  const n = count ?? upToDateCount;
  const chosenSorted = unpaid.slice(0, n);
  const chosen = new Set(chosenSorted);
  const overdue = q.months.filter((m) => m.status === "overdue").length;
  const total = Number(q.monthly_amount) * chosenSorted.length;

  // Clicking an unselected month selects every unpaid month up to it;
  // clicking a selected one unselects it and every month after it.
  function toggle(month: string) {
    const index = unpaid.indexOf(month);
    if (index < 0) return;
    setCount(index < n ? index : index + 1);
    setError(null);
  }

  async function pay() {
    setBusy(true);
    setError(null);
    setPaid(null);
    try {
      const started = childId
        ? await parentApi.payOnlineStart(childId, chosenSorted)
        : await studentApi.payOnlineStart(chosenSorted);
      const result = await openGatewayCheckout(
        started.checkout.gateway,
        started.checkout.options,
      );
      if (childId) {
        await parentApi.payOnlineConfirm(
          childId,
          started.online_payment.id,
          result.payload,
        );
      } else {
        await studentApi.payOnlineConfirm(
          started.online_payment.id,
          result.payload,
        );
      }
      const years = new Set(chosenSorted.map((m) => m.slice(0, 4)));
      setPaid(
        `${formatRupees(total)} received for ${monthRange(chosenSorted)}. ` +
          (years.size > 1 || !years.has(String(new Date().getFullYear()))
            ? "Your receipt is in the history — pick the year to see it."
            : "Your receipt is in the history below.") +
          " The invoice is available once the academy verifies the payment.",
      );
      setCount(0);
      await queryClient.invalidateQueries({
        queryKey: childId
          ? ["parent", "children", childId, "payments"]
          : ["students", "me", "payments"],
      });
    } catch (e) {
      if (e instanceof ApiError && e.code === "earlier_payment_completed") {
        // The window closed earlier actually took the money — now recorded.
        setPaid(e.message);
        setCount(null);
      } else {
        setError(
          e instanceof ApiError || e instanceof Error
            ? e.message
            : "The payment could not be completed. Please try again.",
        );
      }
      // Closed / failed window or a late success: re-read the months from
      // the server (it re-checks any open checkout with the gateway), so
      // the grid never shows a stale "due" for a month that's been paid.
      await queryClient.invalidateQueries({
        queryKey: childId
          ? ["parent", "children", childId, "payments"]
          : ["students", "me", "payments"],
      });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3 border-t border-gray-200 pt-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <p className="text-sm font-semibold text-gray-900">Pay online</p>
          <p className="text-xs text-gray-500">
            {q.payment_type_label} · {formatRupees(q.monthly_amount)} a month ·
            up to 12 months ahead · paid in order, earliest month first
          </p>
        </div>
        <div className="flex gap-1 text-xs">
          <button
            type="button"
            className="rounded px-2 py-1 font-medium text-brand-700 hover:bg-brand-50 disabled:text-gray-300"
            onClick={() => setCount(unpaid.length)}
            disabled={busy || n === unpaid.length}
          >
            Select all
          </button>
          <button
            type="button"
            className="rounded px-2 py-1 font-medium text-gray-600 hover:bg-gray-100 disabled:text-gray-300"
            onClick={() => setCount(0)}
            disabled={busy || n === 0}
          >
            Clear
          </button>
        </div>
      </div>

      {overdue > 0 && (
        <p className="rounded-md bg-red-50 px-3 py-2 text-xs text-red-800">
          {overdue === 1 ? "1 month is" : `${overdue} months are`} overdue.
          Overdue months must be paid first, before this month and upcoming
          months.
        </p>
      )}

      <div
        role="group"
        aria-label="Months to pay"
        className="grid grid-cols-3 gap-2 sm:grid-cols-5 lg:grid-cols-7"
      >
        {q.months.map((m) => {
          const { month, year } = shortMonth(m.billing_period);
          const isPaid = m.status === "paid";
          const isOverdue = m.status === "overdue";
          const isOn = chosen.has(m.billing_period);
          return (
            <button
              key={m.billing_period}
              type="button"
              aria-pressed={isPaid ? undefined : isOn}
              aria-label={`${formatMonth(m.billing_period)}${
                isPaid ? ", paid" : isOverdue ? ", overdue" : ""
              }`}
              disabled={isPaid || busy}
              onClick={() => toggle(m.billing_period)}
              className={`flex flex-col items-center rounded-md border px-2 py-2 text-center transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-500 focus-visible:ring-offset-1 ${
                isPaid
                  ? "cursor-not-allowed border-green-200 bg-green-50 text-green-700"
                  : isOn
                    ? "border-brand-600 bg-brand-600 text-white"
                    : isOverdue
                      ? "border-red-300 bg-red-50 text-red-800 hover:border-red-400"
                      : "border-gray-300 bg-white text-gray-800 hover:border-brand-400 hover:bg-brand-50"
              }`}
            >
              <span className="text-sm font-semibold">{month}</span>
              <span
                className={`text-[11px] ${isOn && !isPaid ? "text-white/80" : "opacity-70"}`}
              >
                {isPaid
                  ? "Paid"
                  : isOverdue && !isOn
                    ? `Overdue · ${year}`
                    : year}
              </span>
            </button>
          );
        })}
      </div>

      <div className="flex flex-col gap-2 rounded-md bg-white p-3 ring-1 ring-gray-200 sm:flex-row sm:items-center sm:justify-between">
        <p className="text-sm text-gray-700" aria-live="polite">
          {chosenSorted.length === 0 ? (
            "Choose the months you want to pay."
          ) : (
            <>
              <span className="font-semibold text-gray-900">
                {chosenSorted.length}{" "}
                {chosenSorted.length === 1 ? "month" : "months"}
              </span>{" "}
              · {monthRange(chosenSorted)}
            </>
          )}
        </p>
        <Button
          onClick={() => void pay()}
          disabled={busy || chosenSorted.length === 0}
          className="w-full sm:w-auto"
        >
          {busy
            ? "Waiting for payment…"
            : chosenSorted.length === 0
              ? "Pay online"
              : `Pay ${formatRupees(total)}`}
        </Button>
      </div>

      {q.gateway_label && (
        <p className="text-[11px] text-gray-500">
          Secure payment via {q.gateway_label}.
        </p>
      )}
      {error && (
        <p role="alert" className="text-xs text-red-600">
          {error}
        </p>
      )}
      {paid && (
        <p
          role="status"
          className="rounded-md bg-green-50 px-3 py-2 text-sm text-green-800"
        >
          {paid}
        </p>
      )}
    </div>
  );
}
