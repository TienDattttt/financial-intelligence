import React, { useCallback } from "react";
import { useLocalSearchParams, useRouter } from "expo-router";

import { ScreenerScreen } from "@/screens/screener";

export default function ScreenerTabRoute(): React.ReactElement {
  const router = useRouter();
  const params = useLocalSearchParams<{ sector?: string | string[] }>();
  const rawSector = Array.isArray(params.sector) ? params.sector[0] : params.sector;
  const initialSector =
    typeof rawSector === "string" && rawSector.trim().length > 0
      ? rawSector.trim()
      : null;

  const handleClearSectorParam = useCallback(() => {
    const maybeRouter = router as { setParams?: (next: Record<string, string | undefined>) => void };
    maybeRouter.setParams?.({ sector: undefined });
  }, [router]);

  return (
    <ScreenerScreen
      initialSector={initialSector}
      onClearSectorParam={handleClearSectorParam}
    />
  );
}
