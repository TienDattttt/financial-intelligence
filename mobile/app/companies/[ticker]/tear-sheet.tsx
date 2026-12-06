import React from "react";
import { useLocalSearchParams } from "expo-router";

import { TearSheetScreen } from "@/screens/company/tear-sheet-screen";

function readSingleParam(value: string | string[] | undefined): string | null {
  const raw = Array.isArray(value) ? value[0] : value;
  return typeof raw === "string" && raw.trim().length > 0 ? raw.trim() : null;
}

export default function CompanyTearSheetRoute(): React.ReactElement {
  const params = useLocalSearchParams<{ ticker?: string | string[] }>();
  const ticker = readSingleParam(params.ticker);
  return <TearSheetScreen ticker={ticker} />;
}
