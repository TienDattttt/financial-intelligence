"use client";

import React, { createContext, useCallback, useContext, useMemo, useState } from "react";
import type { PeriodType, RatioName, StatementScope } from "@/types/api";

export interface SourceLookupTarget {
  ticker: string;
  ratioName: RatioName;
  statementScope: StatementScope;
  periodType: PeriodType;
  periodEndDate?: string | null;
}

export interface ForensicDrawerState {
  open: boolean;
  ticker: string | null;
  runId: string | null;
  triggerEventId: string | null;
}

export interface OpenForensicDrawerInput {
  ticker: string;
  runId?: string | null;
  triggerEventId?: string | null;
}

export interface ForensicDrawerActions {
  openForensicDrawer: (input: OpenForensicDrawerInput) => void;
  closeForensicDrawer: () => void;
}

export interface OverlayStateValue {
  sourceTarget: SourceLookupTarget | null;
  commandOpen: boolean;
  forensicDrawer: ForensicDrawerState;
  openForensicDrawer: (input: OpenForensicDrawerInput) => void;
  closeForensicDrawer: () => void;
  setForensicDrawerRunId: (runId: string | null) => void;
}

export const INITIAL_FORENSIC_DRAWER_STATE: ForensicDrawerState = {
  open: false,
  ticker: null,
  runId: null,
  triggerEventId: null,
};

const NOOP_FORENSIC_ACTIONS: ForensicDrawerActions = {
  openForensicDrawer: () => {},
  closeForensicDrawer: () => {},
};

export const OverlayStateContext = createContext<OverlayStateValue | null>(null);
export const ForensicDrawerActionsContext = createContext<ForensicDrawerActions>(
  NOOP_FORENSIC_ACTIONS,
);

/**
 * Isolated provider holding `forensicDrawer` state separately from `AppContext`
 * so opening, closing, or polling inside `InvestigationDrawer` never re-renders
 * page-level charts or tables (preserving INP <= 200ms).
 */
export function OverlayStateProvider({
  sourceTarget,
  commandOpen,
  children,
}: {
  sourceTarget: SourceLookupTarget | null;
  commandOpen: boolean;
  children: React.ReactNode;
}) {
  const [forensicDrawer, setForensicDrawer] = useState<ForensicDrawerState>(
    INITIAL_FORENSIC_DRAWER_STATE,
  );

  const openForensicDrawer = useCallback((input: OpenForensicDrawerInput) => {
    const cleanTicker = input.ticker.trim().toUpperCase();
    if (!cleanTicker) return;
    setForensicDrawer({
      open: true,
      ticker: cleanTicker,
      runId: input.runId?.trim() || null,
      triggerEventId: input.triggerEventId?.trim() || null,
    });
  }, []);

  const closeForensicDrawer = useCallback(() => {
    setForensicDrawer((prev) =>
      prev.open ? { ...prev, open: false } : prev,
    );
  }, []);

  const setForensicDrawerRunId = useCallback((runId: string | null) => {
    setForensicDrawer((prev) => ({
      ...prev,
      runId: runId?.trim() || null,
    }));
  }, []);

  const actionsValue = useMemo<ForensicDrawerActions>(
    () => ({ openForensicDrawer, closeForensicDrawer }),
    [closeForensicDrawer, openForensicDrawer],
  );

  const overlayValue = useMemo<OverlayStateValue>(
    () => ({
      sourceTarget,
      commandOpen,
      forensicDrawer,
      openForensicDrawer,
      closeForensicDrawer,
      setForensicDrawerRunId,
    }),
    [
      closeForensicDrawer,
      commandOpen,
      forensicDrawer,
      openForensicDrawer,
      setForensicDrawerRunId,
      sourceTarget,
    ],
  );

  return (
    <ForensicDrawerActionsContext.Provider value={actionsValue}>
      <OverlayStateContext.Provider value={overlayValue}>
        {children}
      </OverlayStateContext.Provider>
    </ForensicDrawerActionsContext.Provider>
  );
}

/**
 * Isolated context for high-churn modal/drawer open states (`CommandSearch`,
 * `SourceDrawer`, and `InvestigationDrawer`).
 */
export function useOverlayState(): OverlayStateValue | null {
  return useContext(OverlayStateContext);
}

/**
 * Stable callbacks for opening/closing `InvestigationDrawer` without subscribing
 * to drawer state transitions or polling updates.
 */
export function useForensicDrawerActions(): ForensicDrawerActions {
  return useContext(ForensicDrawerActionsContext);
}
