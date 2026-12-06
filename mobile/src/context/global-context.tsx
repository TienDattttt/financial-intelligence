import React, { createContext, useCallback, useContext, useMemo, useState } from "react";

import type { components } from "@/types/api.generated";

type Schemas = components["schemas"];

export type StatementScope = Schemas["CompanyBenchmarksResponse"]["statement_scope"];
export type PeriodType = Schemas["CompanyBenchmarksResponse"]["period_type"];
export type DataFreshnessItem = Schemas["DataFreshnessItem"];

export const DEFAULT_LAST_TICKER = "DGC";
export const DEFAULT_PERIOD_LABEL = "Mới nhất";

export const STATEMENT_SCOPE_LABELS: Record<StatementScope, string> = {
  CONSOLIDATED: "Hợp nhất",
  SEPARATE: "Công ty mẹ",
};

export interface GlobalContextValue {
  scope: StatementScope;
  periodEndDate: string | null;
  periodLabel: string;
  period: string;
  periodType: PeriodType;
  freshness: DataFreshnessItem | null;
  lastTicker: string;
  setScope: (scope: StatementScope) => void;
  setPeriod: (periodEndDate: string | null, periodLabel?: string) => void;
  setPeriodType: (periodType: PeriodType) => void;
  setFreshness: (freshness: DataFreshnessItem | null) => void;
  setLastTicker: (ticker: string) => void;
}

const GlobalContext = createContext<GlobalContextValue | null>(null);

export interface GlobalContextProviderProps {
  children: React.ReactNode;
  initialScope?: StatementScope;
  initialPeriodEndDate?: string | null;
  initialPeriodLabel?: string;
  initialPeriodType?: PeriodType;
  initialLastTicker?: string;
  initialFreshness?: DataFreshnessItem | null;
}

function normalizeTicker(raw: string): string {
  const cleaned = raw.trim().toUpperCase();
  return cleaned.length > 0 ? cleaned : DEFAULT_LAST_TICKER;
}

export function GlobalContextProvider({
  children,
  initialScope = "CONSOLIDATED",
  initialPeriodEndDate = null,
  initialPeriodLabel = DEFAULT_PERIOD_LABEL,
  initialPeriodType = "QUARTER",
  initialLastTicker = DEFAULT_LAST_TICKER,
  initialFreshness = null,
}: GlobalContextProviderProps): React.ReactElement {
  const [scope, setScopeState] = useState<StatementScope>(initialScope);
  const [periodEndDate, setPeriodEndDate] = useState<string | null>(initialPeriodEndDate);
  const [periodLabel, setPeriodLabel] = useState<string>(initialPeriodLabel);
  const [periodType, setPeriodTypeState] = useState<PeriodType>(initialPeriodType);
  const [freshness, setFreshnessState] = useState<DataFreshnessItem | null>(initialFreshness);
  const [lastTicker, setLastTickerState] = useState<string>(() => normalizeTicker(initialLastTicker));

  const setScope = useCallback((nextScope: StatementScope) => {
    setScopeState(nextScope);
  }, []);

  const setPeriod = useCallback((nextEndDate: string | null, nextLabel?: string) => {
    setPeriodEndDate(nextEndDate);
    if (nextEndDate === null) {
      setPeriodLabel(nextLabel?.trim() || DEFAULT_PERIOD_LABEL);
    } else {
      setPeriodLabel(nextLabel?.trim() || nextEndDate);
    }
  }, []);

  const setPeriodType = useCallback((nextPeriodType: PeriodType) => {
    setPeriodTypeState(nextPeriodType);
  }, []);

  const setFreshness = useCallback((nextFreshness: DataFreshnessItem | null) => {
    setFreshnessState(nextFreshness);
  }, []);

  const setLastTicker = useCallback((nextTicker: string) => {
    setLastTickerState(normalizeTicker(nextTicker));
  }, []);

  const value = useMemo<GlobalContextValue>(
    () => ({
      scope,
      periodEndDate,
      periodLabel,
      period: periodLabel,
      periodType,
      freshness,
      lastTicker,
      setScope,
      setPeriod,
      setPeriodType,
      setFreshness,
      setLastTicker,
    }),
    [
      scope,
      periodEndDate,
      periodLabel,
      periodType,
      freshness,
      lastTicker,
      setScope,
      setPeriod,
      setPeriodType,
      setFreshness,
      setLastTicker,
    ],
  );

  return React.createElement(GlobalContext.Provider, { value }, children);
}

export function useGlobalContext(): GlobalContextValue {
  const ctx = useContext(GlobalContext);
  if (!ctx) {
    throw new Error("useGlobalContext must be used within a GlobalContextProvider");
  }
  return ctx;
}
