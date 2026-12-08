import React from "react";
import { useLocalSearchParams } from "expo-router";

import { InvestigationScreen } from "@/screens/forensic/investigation-screen";

function readSingleParam(value: string | string[] | undefined): string | null {
  const raw = Array.isArray(value) ? value[0] : value;
  return typeof raw === "string" && raw.trim().length > 0 ? raw.trim() : null;
}

export default function InvestigationDetailRoute(): React.ReactElement {
  const params = useLocalSearchParams<{ runId?: string | string[] }>();
  const runIdParam = readSingleParam(params.runId);
  return <InvestigationScreen runId={runIdParam} />;
}
