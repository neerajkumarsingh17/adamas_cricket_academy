import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const posted: unknown[] = [];
const request = vi.fn(async (path: string, init?: RequestInit) => {
  if (path === "/master/branches/")
    return [
      {
        id: "au",
        code: "AU",
        name: "AU",
        location_name: "Barasat",
        is_default: true,
      },
      {
        id: "sl",
        code: "SL",
        name: "Salt Lake",
        location_name: "",
        is_default: false,
      },
    ];
  if (path.startsWith("/master/age-categories/"))
    return {
      next: null,
      previous: null,
      results: [{ id: "u14", name: "Under-14" }],
    };
  if (path.startsWith("/master/venues/"))
    return {
      next: null,
      previous: null,
      results: [{ id: "v1", name: "Main ground" }],
    };
  if (path.startsWith("/coaches/"))
    return {
      next: null,
      previous: null,
      results: [{ id: "c1", person_name: "Coach One" }],
    };
  if (path.startsWith("/batches/fee-suggestion/")) {
    const q = new URLSearchParams(path.split("?")[1]);
    if (q.get("branch") !== "sl")
      return { monthly_fee: null, days_per_week: 1, fee_source: null };
    return q.get("batch_type") === "residential"
      ? {
          monthly_fee: "12000.00",
          days_per_week: null,
          fee_source: "Salt Lake fee chart",
        }
      : {
          monthly_fee: "3300.00",
          days_per_week: 2,
          fee_source: "Salt Lake fee chart",
        };
  }
  if (path === "/batches/" && init?.method === "POST") {
    posted.push(JSON.parse(String(init.body)));
    return { id: "b1" };
  }
  return {};
});
vi.mock("../../../api/client", () => ({
  request: (path: string, init?: RequestInit) => request(path, init),
  requestBlob: vi.fn(),
  ApiError: class ApiError extends Error {},
}));

const { BatchFormModal } = await import("./BatchFormModal");

function renderNewBatchForm() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <BatchFormModal batch={null} onClose={() => {}} />
    </QueryClientProvider>,
  );
}

const select = (label: string) =>
  screen.getByLabelText(label) as HTMLSelectElement;

describe("Batch form — branch", () => {
  afterEach(() => {
    cleanup();
    posted.length = 0;
  });

  it("starts a new batch at the default branch", async () => {
    renderNewBatchForm();

    await waitFor(() => expect(select("Branch").value).toBe("au"));
    expect([...select("Branch").options].map((o) => o.textContent)).toEqual([
      "Select…",
      "AU — Barasat",
      "Salt Lake",
    ]);
  });

  it("sends the chosen branch when the batch is created", async () => {
    renderNewBatchForm();
    await waitFor(() => expect(select("Branch").value).toBe("au"));
    await waitFor(() =>
      expect(select("Venue").options.length).toBeGreaterThan(1),
    );

    fireEvent.change(select("Branch"), { target: { value: "sl" } });
    fireEvent.change(screen.getByLabelText("Name"), {
      target: { value: "U-14 Evening" },
    });
    fireEvent.change(select("Age category"), { target: { value: "u14" } });
    fireEvent.change(select("Coach"), { target: { value: "c1" } });
    fireEvent.change(select("Venue"), { target: { value: "v1" } });
    // The weekday buttons sit inside the "Weekdays" <label>, so find by text.
    fireEvent.click(screen.getByText("Mon"));
    fireEvent.change(screen.getByLabelText("Start time"), {
      target: { value: "16:00" },
    });
    fireEvent.change(screen.getByLabelText("End time"), {
      target: { value: "18:00" },
    });
    fireEvent.change(screen.getByLabelText("Monthly fee (₹)"), {
      target: { value: "3500" },
    });
    fireEvent.change(select("Batch type"), {
      target: { value: "residential" },
    });
    fireEvent.change(select("Session"), { target: { value: "evening" } });
    fireEvent.click(screen.getByRole("button", { name: "Create batch" }));

    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toMatchObject({
      branch: "sl",
      name: "U-14 Evening",
      batch_type: "residential",
      session: "evening",
      monthly_fee: "3500",
    });
    expect(posted[0]).not.toHaveProperty("residential_monthly_fee");
  });

  it("fills the fee from the branch fee chart and keeps it editable", async () => {
    renderNewBatchForm();
    await waitFor(() => expect(select("Branch").value).toBe("au"));
    const fee = () =>
      screen.getByLabelText("Monthly fee (₹)") as HTMLInputElement;

    fireEvent.change(select("Branch"), { target: { value: "sl" } });
    fireEvent.change(select("Batch type"), {
      target: { value: "non_residential" },
    });
    fireEvent.click(screen.getByText("Mon"));
    fireEvent.click(screen.getByText("Wed"));
    await waitFor(() => expect(fee().value).toBe("3300.00"));

    fireEvent.change(select("Batch type"), {
      target: { value: "residential" },
    });
    await waitFor(() => expect(fee().value).toBe("12000.00"));

    // The user can type over it…
    fireEvent.change(fee(), { target: { value: "11000" } });
    expect(fee().value).toBe("11000");

    // …but changing type / branch resets it to that chart price, or blank.
    fireEvent.change(select("Batch type"), {
      target: { value: "non_residential" },
    });
    await waitFor(() => expect(fee().value).toBe("3300.00"));
    fireEvent.change(select("Branch"), { target: { value: "au" } });
    await waitFor(() => expect(fee().value).toBe(""));
    expect(screen.getByText(/the fee is left blank/)).toBeTruthy();
  });
});
