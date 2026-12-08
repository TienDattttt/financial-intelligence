import React, { useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import type { AlertNotificationItem } from "@/api/queries/alerts";
import {
  FORENSIC_ANALYST_ROLES,
  hasAllowedRole,
  useForensicInvestigationsQuery,
} from "@/api/queries/forensic-agent";
import { useSession } from "@/auth/session-provider";
import { useTheme } from "@/theme/theme-context";
import { indexRunsByEventId } from "./forensic-helpers";
import { InvestigationSheet } from "./investigation-sheet";

export interface AlertForensicActionProps {
  readonly ticker: string;
  readonly notificationId: string;
  readonly hasExistingDossier: boolean;
  readonly onPress: () => void;
}

export function AlertForensicAction({
  ticker,
  notificationId,
  hasExistingDossier,
  onPress,
}: AlertForensicActionProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const label = hasExistingDossier ? "Xem hồ sơ AI" : "Điều tra AI";

  return (
    <View
      style={[
        styles.bar,
        {
          borderTopColor: colors.border.default,
          backgroundColor: colors.surface.surfaceMuted,
          paddingHorizontal: spacing[3],
          paddingVertical: spacing[1],
        },
      ]}
    >
      <Pressable
        testID={`s17-forensic-action-${notificationId}`}
        onPress={onPress}
        accessibilityRole="button"
        accessibilityLabel={`${label} cho cảnh báo ${ticker}`}
        style={({ pressed }) => [
          styles.actionBtn,
          {
            backgroundColor: pressed ? colors.surface.surfaceHover : colors.brand.accentSoft,
            borderColor: colors.brand.accentInk,
            borderRadius: radius.sm,
            paddingHorizontal: spacing["2_5"],
          },
        ]}
      >
        <Text
          style={{
            color: colors.brand.accentInk,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            fontWeight: "700",
          }}
        >
          {label}
        </Text>
      </Pressable>
    </View>
  );
}

export function useAlertForensicLauncher(enabled: boolean): {
  readonly renderCardAction: (item: AlertNotificationItem) => React.ReactNode;
  readonly sheetElement: React.ReactNode;
} {
  const session = useSession();
  const [target, setTarget] = useState<{
    readonly ticker: string;
    readonly eventId: string;
    readonly runId: string | null;
  } | null>(null);

  const canRun =
    session.status === "authenticated" &&
    hasAllowedRole(session.user?.role, FORENSIC_ANALYST_ROLES);

  const runsQuery = useForensicInvestigationsQuery(
    { limit: 50, offset: 0 },
    { enabled: enabled && canRun },
  );

  const runByEventId = useMemo(
    () => indexRunsByEventId(runsQuery.data?.items ?? []),
    [runsQuery.data?.items],
  );

  const renderCardAction = (item: AlertNotificationItem): React.ReactNode => {
    if (!canRun || !item.event_id) {
      return null;
    }
    const evId = item.event_id;
    const matchedRunId = runByEventId.get(evId) ?? null;
    return (
      <AlertForensicAction
        ticker={item.ticker}
        notificationId={item.notification_id}
        hasExistingDossier={matchedRunId !== null}
        onPress={() =>
          setTarget({
            ticker: item.ticker,
            eventId: evId,
            runId: matchedRunId,
          })
        }
      />
    );
  };

  const sheetElement = target ? (
    <InvestigationSheet
      visible
      ticker={target.ticker}
      triggerEventId={target.eventId}
      initialRunId={target.runId}
      onClose={() => setTarget(null)}
    />
  ) : null;

  return { renderCardAction, sheetElement };
}

const styles = StyleSheet.create({
  bar: {
    borderTopWidth: 1,
    flexDirection: "row",
    justifyContent: "flex-end",
  },
  actionBtn: {
    minHeight: 44,
    justifyContent: "center",
    alignItems: "center",
    borderWidth: 1,
    borderCurve: "continuous",
  },
});
