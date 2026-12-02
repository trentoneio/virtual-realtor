import { describe, expect, it } from "vitest";
import { checkedLabel, formatCommute, formatMoney, scoreColor } from "./format";

describe("checkedLabel", () => {
  const now = Date.parse("2026-12-01T12:00:00Z");
  it("is relative to the latest check", () => {
    expect(
      checkedLabel("2026-12-01T10:00:00Z", "2026-11-30T10:00:00Z", "2026-12-01T16:00:00Z", now),
    ).toBe("Last checked 2 h ago · next in 4 h");
  });
  it("handles never checked", () => {
    expect(checkedLabel(null, null, "2026-12-01T16:00:00Z", now)).toBe("Never checked");
  });
});

describe("formatMoney", () => {
  it("formats dollars with separators", () => {
    expect(formatMoney(389000)).toBe("$389,000");
  });
});

describe("formatCommute", () => {
  it("marks padded estimates with an asterisk", () => {
    expect(
      formatCommute({ minutes: 31, estimated: true, padded: true }),
    ).toBe("~31 min*");
  });
  it("shows unpadded estimates without an asterisk", () => {
    expect(
      formatCommute({ minutes: 22, estimated: true, padded: false }),
    ).toBe("~22 min");
  });
  it("says unavailable when minutes are missing", () => {
    expect(
      formatCommute({ minutes: null, estimated: true, padded: false }),
    ).toBe("unavailable");
  });
});

describe("scoreColor", () => {
  it("buckets scores", () => {
    expect(scoreColor(80)).toBe("high");
    expect(scoreColor(79.9)).toBe("mid");
    expect(scoreColor(60)).toBe("mid");
    expect(scoreColor(59.9)).toBe("low");
    expect(scoreColor(null)).toBe("none");
  });
});
