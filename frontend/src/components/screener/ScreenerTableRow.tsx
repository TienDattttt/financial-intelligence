"use client";

import * as React from "react";
import { flexRender, type Row } from "@tanstack/react-table";
import type { ScreenerColumnMeta } from "@/components/screener/screener-table-columns";
import { cn } from "@/lib/utils";
import type { ScreenerItem } from "@/types/api";

export interface ScreenerTableRowProps {
  row: Row<ScreenerItem>;
  density: "compact" | "comfortable";
  isSelected: boolean;
  disableCompare: boolean;
  isWatched: boolean;
  watchlistBusy: boolean;
  visibleColumnKey: string;
}

export const ScreenerTableRow = React.memo(
  function ScreenerTableRow({ row, density }: ScreenerTableRowProps) {
    return (
      <tr className="border-b border-border/60 transition-colors duration-150 hover:bg-surface-muted/40">
        {row.getVisibleCells().map((cell, idx) => {
          const meta = cell.column.columnDef.meta as
            | ScreenerColumnMeta
            | undefined;
          const align = meta?.align ?? (idx <= 1 ? "left" : "right");
          return (
            <td
              key={cell.id}
              className={cn(
                "px-1.5 first:pl-2.5 last:pr-2.5",
                density === "compact" ? "py-1.5 whitespace-nowrap" : "py-2.5",
                idx === 0 &&
                  "text-left md:sticky md:left-0 md:z-20 md:border-r md:border-border-strong md:bg-surface md:shadow-[2px_0_6px_-2px_rgba(15,23,42,0.08)] dark:md:shadow-[2px_0_8px_-2px_rgba(0,0,0,0.45)]",
                idx !== 0 && (align === "left" ? "text-left" : "text-right"),
              )}
            >
              {flexRender(cell.column.columnDef.cell, cell.getContext())}
            </td>
          );
        })}
      </tr>
    );
  },
  (prev, next) =>
    prev.row.original === next.row.original &&
    prev.density === next.density &&
    prev.isSelected === next.isSelected &&
    prev.disableCompare === next.disableCompare &&
    prev.isWatched === next.isWatched &&
    prev.watchlistBusy === next.watchlistBusy &&
    prev.visibleColumnKey === next.visibleColumnKey,
);
