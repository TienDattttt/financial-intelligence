import React from "react";
import { useLocalSearchParams } from "expo-router";

import { StressTestScreen } from "@/screens/stress-test";

export default function StressTestRoute(): React.ReactElement {
  const params = useLocalSearchParams<Record<string, string | string[] | undefined>>();
  return <StressTestScreen initialRouteParams={params} />;
}
