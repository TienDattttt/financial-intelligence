import React from "react";
import { useLocalSearchParams } from "expo-router";

import { ScreenerScreen } from "@/screens/screener";

export default function ScreenerTabRoute(): React.ReactElement {
  const params = useLocalSearchParams<{ sector?: string | string[] }>();
  const rawSector = Array.isArray(params.sector) ? params.sector[0] : params.sector;
  const initialSector =
    typeof rawSector === "string" && rawSector.trim().length > 0
      ? rawSector.trim()
      : null;

  return <ScreenerScreen initialSector={initialSector} />;
}
