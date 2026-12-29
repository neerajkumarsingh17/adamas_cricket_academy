import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { ApiError } from "../../../api/client";
import { Button } from "../../../components/Button";
import { Field, inputClass } from "../../../components/Field";
import { Modal } from "../../../components/Modal";
import type { Batch, FeeSuggestion } from "../api/batch";
import {
  useAgeCategories,
  useBatchFeeSuggestion,
  useBranches,
  useCoaches,
  useCreateBatch,
  useUpdateBatch,
  useVenues,
} from "../hooks/useBatches";

const WEEKDAYS: { value: string; label: string }[] = [
  { value: "1", label: "Mon" },
  { value: "2", label: "Tue" },
  { value: "3", label: "Wed" },
  { value: "4", label: "Thu" },
  { value: "5", label: "Fri" },
  { value: "6", label: "Sat" },
  { value: "7", label: "Sun" },
];

const schema = z.object({
  name: z.string().min(1, "Required"),
  branch: z.string().min(1, "Required"),
  age_category: z.string().min(1, "Required"),
  coach: z.string().min(1, "Required"),
  venue: z.string().min(1, "Required"),
  capacity: z.string().min(1, "Required"),
  start_time: z.string().min(1, "Required"),
  end_time: z.string().min(1, "Required"),
  batch_type: z.enum(["non_residential", "residential"], {
    message: "Required",
  }),
  session: z.enum(["morning", "evening"], { message: "Required" }),
  monthly_fee: z
    .string()
    .min(1, "Required")
    .refine((v) => Number(v) > 0, "Must be greater than zero"),
});

type FormValues = z.infer<typeof schema>;

// Backend field_errors keys line up with BatchWriteSerializer's field
// names, which match these form field names 1:1 — checked against this
// set before calling RHF's setError, since a name outside it (e.g.
// "weekdays", not a react-hook-form-registered field here) would throw.
const FORM_FIELD_NAMES = new Set(Object.keys(schema.shape));

// mirrors apps.academics.batch.serializers.BatchWriteSerializer — shared
// by both the "Create batch" flow (BatchListPage) and "Edit batch"
// (BatchRosterPage), wrapping the existing Modal primitive the same way
// FilePreviewModal does.
export function BatchFormModal({
  batch,
  onClose,
}: {
  batch: Batch | null;
  onClose: () => void;
}) {
  const { data: ageCategories } = useAgeCategories();
  const { data: venues } = useVenues();
  const { data: branches } = useBranches();
  const { data: coaches } = useCoaches();
  const createBatch = useCreateBatch();
  const updateBatch = useUpdateBatch(batch?.id ?? "");
  const [weekdays, setWeekdays] = useState<Set<string>>(
    new Set(batch ? batch.weekdays.split(",").filter(Boolean) : []),
  );
  const [weekdaysTouched, setWeekdaysTouched] = useState(false);

  const {
    register,
    handleSubmit,
    setError,
    getValues,
    setValue,
    watch,
    formState: { errors },
  } = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: batch
      ? {
          name: batch.name,
          branch: batch.branch ?? "",
          age_category: batch.age_category,
          coach: batch.coach.id,
          venue: batch.venue,
          capacity: String(batch.capacity),
          start_time: batch.start_time.slice(0, 5),
          end_time: batch.end_time.slice(0, 5),
          batch_type: batch.batch_type,
          session: batch.session,
          monthly_fee: batch.monthly_fee,
        }
      : { capacity: "20" },
  });

  const mutation = batch ? updateBatch : createBatch;

  // Fee follows the selected branch's fee chart (type + days a week =
  // number of weekdays). Every change of branch / type / weekdays resets
  // it to the chart price — or blank when the chart has none — and the
  // user can still type over it. An existing batch keeps its saved fee
  // until one of those three is changed.
  const weekdaysKey = [...weekdays].sort().join(",");
  const branchValue = watch("branch");
  const typeValue = watch("batch_type");
  const feeSuggestion = useBatchFeeSuggestion(
    branchValue,
    typeValue,
    weekdaysKey,
  );
  const suggestedFee = feeSuggestion.data?.monthly_fee ?? null;
  const selectionKey = `${branchValue ?? ""}|${typeValue ?? ""}|${
    typeValue === "residential" ? "" : weekdaysKey
  }`;
  const lastAppliedKey = useRef<string | null>(batch ? selectionKey : null);
  const lookupReady =
    !!branchValue &&
    !!typeValue &&
    (typeValue === "residential" || weekdaysKey.length > 0);
  useEffect(() => {
    if (lastAppliedKey.current === selectionKey) return;
    if (lookupReady && feeSuggestion.isFetching) return; // wait for the answer
    lastAppliedKey.current = selectionKey;
    setValue("monthly_fee", lookupReady && suggestedFee ? suggestedFee : "", {
      shouldValidate: lookupReady && !!suggestedFee,
    });
  }, [
    selectionKey,
    lookupReady,
    feeSuggestion.isFetching,
    suggestedFee,
    setValue,
  ]);
  const currentFee = watch("monthly_fee");

  // A new batch starts at the default branch once the list has loaded,
  // unless one was already picked.
  const defaultBranchId = branches?.find((b) => b.is_default)?.id;
  useEffect(() => {
    if (!batch && defaultBranchId && !getValues("branch"))
      setValue("branch", defaultBranchId);
  }, [batch, defaultBranchId, getValues, setValue]);

  function toggleWeekday(value: string) {
    setWeekdaysTouched(true);
    setWeekdays((current) => {
      const next = new Set(current);
      if (next.has(value)) next.delete(value);
      else next.add(value);
      return next;
    });
  }

  async function onSubmit(values: FormValues) {
    if (weekdays.size === 0) {
      setWeekdaysTouched(true);
      return;
    }
    const body = {
      name: values.name,
      branch: values.branch,
      age_category: values.age_category,
      coach: values.coach,
      venue: values.venue,
      capacity: Number(values.capacity),
      weekdays: [...weekdays].sort().join(","),
      start_time: `${values.start_time}:00`,
      end_time: `${values.end_time}:00`,
      batch_type: values.batch_type,
      session: values.session,
      monthly_fee: values.monthly_fee,
      is_active: batch?.is_active ?? true,
    };
    try {
      await mutation.mutateAsync(body);
      onClose();
    } catch (err) {
      // Top-level message surfaced below via mutation.error; field-level
      // messages (e.g. "Must be greater than zero." on monthly_fee from
      // the backend's MinValueValidator) go under their own input too,
      // same convention as DirectAdmission's fieldErrors handling.
      if (err instanceof ApiError) {
        for (const [field, messages] of Object.entries(err.fieldErrors)) {
          if (FORM_FIELD_NAMES.has(field) && messages[0]) {
            setError(field as keyof FormValues, { message: messages[0] });
          }
        }
      }
    }
  }

  return (
    <Modal
      title={batch ? "Edit batch" : "Create batch"}
      onClose={onClose}
      size="lg"
    >
      <form
        className="space-y-4 p-5"
        onSubmit={(e) => void handleSubmit(onSubmit)(e)}
      >
        <Field label="Branch" error={errors.branch?.message}>
          <select className={inputClass} {...register("branch")}>
            <option value="">Select…</option>
            {branches?.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
                {b.location_name ? ` — ${b.location_name}` : ""}
              </option>
            ))}
          </select>
        </Field>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <Field label="Batch type" error={errors.batch_type?.message}>
            <select
              className={inputClass}
              disabled={!!batch && batch.enrolled_count > 0}
              {...register("batch_type")}
            >
              <option value="">Select…</option>
              <option value="non_residential">Non-Residential</option>
              <option value="residential">Residential</option>
            </select>
          </Field>
          <Field label="Session" error={errors.session?.message}>
            <select className={inputClass} {...register("session")}>
              <option value="">Select…</option>
              <option value="morning">Morning</option>
              <option value="evening">Evening</option>
            </select>
          </Field>
          <Field label="Name" error={errors.name?.message}>
            <input className={inputClass} {...register("name")} />
          </Field>
        </div>
        <p className="-mt-2 text-xs text-gray-500">
          Students are placed by type: Residential students join Residential
          batches only. Attendance is taken for Non-Residential batches only.
          {batch &&
            batch.enrolled_count > 0 &&
            " Type is locked while students are enrolled."}
        </p>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <Field label="Age category" error={errors.age_category?.message}>
            <select className={inputClass} {...register("age_category")}>
              <option value="">Select…</option>
              {ageCategories?.results.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Coach" error={errors.coach?.message}>
            <select className={inputClass} {...register("coach")}>
              <option value="">Select…</option>
              {coaches?.results.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.person_name}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Venue" error={errors.venue?.message}>
            <select className={inputClass} {...register("venue")}>
              <option value="">Select…</option>
              {venues?.results.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.name}
                </option>
              ))}
            </select>
          </Field>
        </div>

        <Field label="Weekdays">
          <div className="flex flex-wrap gap-2">
            {WEEKDAYS.map((day) => {
              const selected = weekdays.has(day.value);
              return (
                <button
                  key={day.value}
                  type="button"
                  aria-pressed={selected}
                  onClick={() => toggleWeekday(day.value)}
                  className={`min-h-[44px] min-w-[44px] rounded-md px-3 text-sm font-medium transition-colors ${
                    selected
                      ? "bg-brand-600 text-white"
                      : "border border-gray-300 bg-white text-gray-700 hover:bg-gray-50"
                  }`}
                >
                  {day.label}
                </button>
              );
            })}
          </div>
          {weekdaysTouched && weekdays.size === 0 && (
            <span className="mt-1 block text-xs text-red-600">
              Select at least one weekday.
            </span>
          )}
        </Field>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-4">
          <Field label="Start time" error={errors.start_time?.message}>
            <input
              type="time"
              className={inputClass}
              {...register("start_time")}
            />
          </Field>
          <Field label="End time" error={errors.end_time?.message}>
            <input
              type="time"
              className={inputClass}
              {...register("end_time")}
            />
          </Field>
          <Field label="Capacity" error={errors.capacity?.message}>
            <input
              type="number"
              min="1"
              className={inputClass}
              {...register("capacity")}
            />
          </Field>
          <Field label="Monthly fee (₹)" error={errors.monthly_fee?.message}>
            <input
              type="number"
              step="0.01"
              min="0.01"
              className={inputClass}
              {...register("monthly_fee")}
            />
          </Field>
        </div>

        {!!branchValue && typeValue === "non_residential" && !weekdaysKey && (
          <p className="-mt-2 text-xs text-gray-500">
            Pick the weekdays to get this branch&apos;s fee chart price.
          </p>
        )}
        <FeeChartHint
          isFetching={feeSuggestion.isFetching}
          suggestion={feeSuggestion.data}
          currentFee={currentFee}
          onUse={() => {
            if (suggestedFee)
              setValue("monthly_fee", suggestedFee, { shouldValidate: true });
          }}
        />

        {mutation.isError && (
          <p className="text-sm text-red-600">
            {mutation.error instanceof ApiError
              ? Object.keys(mutation.error.fieldErrors ?? {}).some((f) =>
                  FORM_FIELD_NAMES.has(f),
                )
                ? `${mutation.error.message} Check the highlighted field(s) below.`
                : mutation.error.message
              : "Could not save this batch."}
          </p>
        )}

        <div className="flex justify-end gap-2 border-t border-gray-100 pt-4">
          <Button variant="ghost" type="button" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={mutation.isPending}>
            {mutation.isPending
              ? "Saving…"
              : batch
                ? "Save changes"
                : "Create batch"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

function FeeChartHint({
  isFetching,
  suggestion,
  currentFee,
  onUse,
}: {
  isFetching: boolean;
  suggestion: FeeSuggestion | undefined;
  currentFee: string | undefined;
  onUse: () => void;
}) {
  if (isFetching && !suggestion)
    return (
      <p className="-mt-2 text-xs text-gray-500">Checking the fee chart…</p>
    );
  if (!suggestion) return null;
  if (!suggestion.monthly_fee)
    return (
      <p className="-mt-2 text-xs text-amber-700">
        No fee chart price for this branch
        {suggestion.days_per_week
          ? ` at ${suggestion.days_per_week} days a week`
          : ""}{" "}
        — the fee is left blank; enter it yourself.
      </p>
    );
  const matches = Number(currentFee) === Number(suggestion.monthly_fee);
  return (
    <p className="-mt-2 flex flex-wrap items-center gap-2 text-xs text-gray-500">
      <span>
        {suggestion.fee_source}: ₹{suggestion.monthly_fee}/month
        {suggestion.days_per_week
          ? ` (${suggestion.days_per_week} days a week)`
          : " (residential, all days)"}
        {matches ? " — applied. You can still change it." : "."}
      </span>
      {!matches && (
        <button
          type="button"
          onClick={onUse}
          className="font-medium text-brand-700 underline hover:text-brand-800"
        >
          Use ₹{suggestion.monthly_fee}
        </button>
      )}
    </p>
  );
}
