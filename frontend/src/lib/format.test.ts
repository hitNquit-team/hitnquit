import { describe, expect, it } from "vitest";
import { aboutTenure, longTenure, percent, plural, shortTenure } from "./format";

describe("tenure in words", () => {
  it.each([
    [0, "0 місяців", "0 міс.", "0 місяців"],
    [1, "1 місяць", "1 міс.", "1 місяця"],
    [12, "1 рік", "1 р.", "1 року"],
    [30, "2 роки 6 місяців", "2 р. 6 міс.", "2 років 6 місяців"],
    [52.71, "4 роки 5 місяців", "4 р. 5 міс.", "4 років 5 місяців"],
    [132, "11 років", "11 р.", "11 років"],
    [253, "21 рік 1 місяць", "21 р. 1 міс.", "21 року 1 місяця"],
  ])("%d months", (months, long, short, about) => {
    expect(longTenure(months)).toBe(long);
    expect(shortTenure(months)).toBe(short);
    expect(aboutTenure(months)).toBe(about);
  });

  it("rounds before splitting, so 11.6 months is one year", () => {
    expect(longTenure(11.6)).toBe("1 рік");
  });
});

describe("numbers", () => {
  it("picks the Ukrainian plural form", () => {
    expect([1, 2, 5, 11, 21, 22].map((n) => plural(n, "людина", "людини", "людей"))).toEqual([
      "людина", "людини", "людей", "людей", "людина", "людини",
    ]);
  });

  it("writes a share as a whole percent", () => {
    expect(percent(0.3005)).toBe("30 %");
  });
});
