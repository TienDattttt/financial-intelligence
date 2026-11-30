import { describe, expect, it } from "vitest";
import { selectWorkspaceWatchlist } from "@/lib/watchlist-store";

describe("workspace watchlist selection", () => {
  const energy = { watchlist_id: "energy", is_default: false };
  const primary = { watchlist_id: "primary", is_default: true };

  it("uses the same server default for shortcuts when another list is first", () => {
    expect(selectWorkspaceWatchlist([energy, primary])).toBe(primary);
  });

  it("honors an existing selection and falls back when it was deleted", () => {
    expect(selectWorkspaceWatchlist([energy, primary], "energy")).toBe(energy);
    expect(selectWorkspaceWatchlist([energy], "deleted")).toBe(energy);
    expect(selectWorkspaceWatchlist([])).toBeNull();
  });
});
