/** The accuracy report (docs/detection.md, batch 3d). */
import { describe, expect, it, vi } from "vitest";

import { describeRange, describeWrong, getAccuracy, percent, shortType, type AccuracyReport } from "@/lib/accuracy";

const NOT_READY: AccuracyReport = {
  ready: false,
  reason: "No answer key saved. Upload it above.",
  labels: 0,
  flags: 115,
  last_scan: null,
};

describe("getAccuracy", () => {
  it("reads the report through the backend proxy, never cached", async () => {
    const fetchFn = vi.fn<typeof fetch>(async () => Response.json(NOT_READY));
    expect(await getAccuracy(fetchFn)).toEqual(NOT_READY);
    const [url, init] = fetchFn.mock.calls[0];
    expect(url).toBe("/api/backend/accuracy");
    expect(init?.cache).toBe("no-store");
  });

  it("explains a refusal, a failure and no connection", async () => {
    const status = (code: number) => vi.fn<typeof fetch>(async () => new Response("", { status: code }));
    await expect(getAccuracy(status(403))).rejects.toThrow("Only an Admin can see the accuracy report.");
    await expect(getAccuracy(status(500))).rejects.toThrow("(error 500)");
    const offline = vi.fn<typeof fetch>(async () => {
      throw new TypeError("network");
    });
    await expect(getAccuracy(offline)).rejects.toThrow("Could not reach the server");
  });
});

describe("percent", () => {
  it("rounds to whole percents, but never a near miss to 100% or 0%", () => {
    expect(percent(1)).toBe("100%");
    expect(percent(0)).toBe("0%");
    expect(percent(0.9778)).toBe("98%");
    expect(percent(0.6667)).toBe("67%");
    expect(percent(0.9978)).toBe("99.8%");
    expect(percent(0.003)).toBe("0.3%");
    expect(percent(null)).toBe("–");
  });
});

describe("describeWrong", () => {
  it("says where a check's other flags landed", () => {
    expect(
      describeWrong({
        wrong: [
          { txn_id: "KL-1", on: "anomaly", type: "split_under_limit" },
          { txn_id: "KL-2", on: "normal" },
        ],
        on_other_anomaly: 1,
        on_decoy: 0,
        on_normal: 1,
      }),
    ).toBe("1 on a split, 1 on a normal row");
    expect(
      describeWrong({
        wrong: [
          { txn_id: "KL-1", on: "anomaly", type: "split_under_limit" },
          { txn_id: "KL-2", on: "anomaly", type: "budget_overrun" },
          { txn_id: "KL-3", on: "decoy", note: null },
          { txn_id: "KL-4", on: "decoy", note: null },
        ],
        on_other_anomaly: 2,
        on_decoy: 2,
        on_normal: 0,
      }),
    ).toBe("2 on other anomalies, 2 on decoys");
    expect(describeWrong({ wrong: [], on_other_anomaly: 0, on_decoy: 0, on_normal: 0 })).toBe("");
  });

  it("names anomaly types briefly", () => {
    expect(shortType("budget_overrun")).toBe("budget overrun");
    expect(shortType("something_new")).toBe("something new");
    expect(shortType(null)).toBe("another");
  });
});

describe("describeRange", () => {
  it("names the months, whatever the local time zone", () => {
    expect(describeRange("2026-07-01", "2026-12-31")).toBe("Jul 2026 to Dec 2026");
  });
});
