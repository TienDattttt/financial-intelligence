"use client";

import { createContext, useContext } from "react";
import type { PeriodType, RatioName, StatementScope } from "@/types/api";

export interface SourceLookupTarget {
  ticker: string;
  ratioName: RatioName;
  statementScope: StatementScope;
  periodType: PeriodType;
  periodEndDate?: string | null;
}

export interface OverlayStateValue {
  sourceTarget: SourceLookupTarget | null;
  commandOpen: boolean;
}

export const OverlayStateContext = createContext<OverlayStateValue | null>(null);

/**
 * Isolated context for high-churn modal/drawer open states (`CommandSearch` and
 * `SourceDrawer`). Separating this from `AppContext` prevents page-wide
 * re-renders across charts and tables whenever an overlay opens or closes.
 */
export function useOverlayState(): OverlayStateValue | null {
  return useContext(OverlayStateContext);
}
