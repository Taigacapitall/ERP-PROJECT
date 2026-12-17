import { describe, expect, it } from "vitest";

import { totalsByCurrency } from "@/components/data-table/core/totals";

import { columns, line } from "./fixtures";

describe("totaux", () => {
  it("additionne par devise sans mélange, à la plus grande échelle", () => {
    const rows = [
      line("a", { amount: "0.1" }),
      line("b", { amount: "0.205" }),
      line("c", { amount: "1000", currency: "CDF" }),
      line("d", { amount: "-250", currency: "CDF" }),
      line("e", { amount: null }),
      line("f", { amount: "5", currency: null }),
      line("g", { amount: "1,5" }),
    ];
    expect(totalsByCurrency(rows, columns)).toEqual([
      { columnId: "amount", currency: "CDF", total: "750", rowCount: 2, invalidCount: 0 },
      { columnId: "amount", currency: "USD", total: "0.305", rowCount: 2, invalidCount: 1 },
      { columnId: "amount", currency: null, total: "5", rowCount: 1, invalidCount: 0 },
    ]);
  });

  it("reste exact sur de grands nombres", () => {
    const rows = [line("a", { amount: "9007199254740992" }), line("b", { amount: "1" })];
    expect(totalsByCurrency(rows, columns)[0]?.total).toBe("9007199254740993");
  });

  it("ne produit rien sans ligne", () => {
    expect(totalsByCurrency([], columns)).toEqual([]);
  });
});
