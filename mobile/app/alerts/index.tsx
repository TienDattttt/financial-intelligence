import React from "react";
import { useLocalSearchParams } from "expo-router";

import { AlertsScreen } from "@/screens/alerts";

function readSingleParam(value: string | string[] | undefined): string | null {
  const raw = Array.isArray(value) ? value[0] : value;
  return typeof raw === "string" && raw.trim().length > 0 ? raw.trim() : null;
}

export default function AlertsRoute(): React.ReactElement {
  const params = useLocalSearchParams<{ tab?: string | string[] }>();
  const initialTab = readSingleParam(params.tab);

  return <AlertsScreen initialTab={initialTab} />;
}
