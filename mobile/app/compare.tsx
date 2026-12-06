import React, { useCallback } from "react";
import { useLocalSearchParams, useRouter } from "expo-router";

import { CompareScreen } from "@/screens/compare";

export default function CompareRoute(): React.ReactElement {
  const router = useRouter();
  const params = useLocalSearchParams<{ tickers?: string | string[] }>();

  const handleTickersParamChange = useCallback(
    (nextTickers: readonly string[]) => {
      const maybeRouter = router as {
        setParams?: (next: Record<string, string | undefined>) => void;
      };
      maybeRouter.setParams?.({
        tickers: nextTickers.length > 0 ? nextTickers.join(",") : undefined,
      });
    },
    [router],
  );

  return (
    <CompareScreen
      initialTickersParam={params.tickers}
      onTickersParamChange={handleTickersParamChange}
    />
  );
}
