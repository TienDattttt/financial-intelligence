// @vitest-environment jsdom
import * as React from "react";
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { AnimatedNumber } from "@/components/ui/animated-number";
import { MINUS_SIGN } from "@/lib/format";

afterEach(() => {
  cleanup();
});

describe("AnimatedNumber rolling digits & semantic flash", () => {
  it("formats vi-VN numbers with tabular-nums, true minus sign, suffix, and null fallback", () => {
    const { rerender } = render(
      React.createElement(AnimatedNumber, {
        value: 1234.5,
        decimals: 1,
        suffix: " tỷ",
      }),
    );
    expect(screen.getByText("1.234,5 tỷ")).toBeTruthy();

    rerender(
      React.createElement(AnimatedNumber, {
        value: -12.3,
        decimals: 1,
        suffix: "%",
      }),
    );
    expect(screen.getByText(`${MINUS_SIGN}12,3%`)).toBeTruthy();

    rerender(
      React.createElement(AnimatedNumber, {
        value: null,
        fallback: "N/A",
      }),
    );
    expect(screen.getByText("N/A")).toBeTruthy();
  });

  it("triggers one-shot semantic flash-down when higherIsWorse value rises and flash-up when it falls", () => {
    const { container, rerender } = render(
      React.createElement(AnimatedNumber, {
        value: 12.5,
        decimals: 1,
        suffix: "%",
        flashOnChange: true,
        higherIsWorse: true,
      }),
    );
    // Initial render must not flash
    expect(container.querySelector(".flash-up")).toBeNull();
    expect(container.querySelector(".flash-down")).toBeNull();

    // Risk rises (12.5% -> 18.2%): flashes down (red)
    rerender(
      React.createElement(AnimatedNumber, {
        value: 18.2,
        decimals: 1,
        suffix: "%",
        flashOnChange: true,
        higherIsWorse: true,
      }),
    );
    expect(container.querySelector(".flash-down")).not.toBeNull();
    expect(container.querySelector(".flash-up")).toBeNull();

    // Risk falls (18.2% -> 9.4%): flashes up (green)
    rerender(
      React.createElement(AnimatedNumber, {
        value: 9.4,
        decimals: 1,
        suffix: "%",
        flashOnChange: true,
        higherIsWorse: true,
      }),
    );
    expect(container.querySelector(".flash-up")).not.toBeNull();
    expect(container.querySelector(".flash-down")).toBeNull();
  });
});
