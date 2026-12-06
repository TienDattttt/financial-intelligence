import React from "react";
import { Redirect, type Href } from "expo-router";

import { useGlobalContext } from "@/context/global-context";

/**
 * Tab 3 route entry fallback. Tab taps are intercepted in `(tabs)/_layout.tsx`
 * via `listeners.tabPress` so back navigation never loops; direct deep links to
 * `/company-entry` redirect cleanly to the active company dossier.
 */
export default function CompanyEntryPlaceholder(): React.ReactElement {
  const { lastTicker } = useGlobalContext();
  return <Redirect href={`/companies/${encodeURIComponent(lastTicker)}` as Href} />;
}
