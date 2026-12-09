"use client";

import * as React from "react";
import { Smartphone, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/primitives";
import {
  useAlertPushDevices,
  useDeactivatePushDeviceMutation,
} from "@/hooks/use-alerts";
import { formatDateVi } from "@/lib/format";

export function PushDevicesCard({
  enabled,
  pushEnabled,
  onChangePushEnabled,
}: {
  enabled: boolean;
  pushEnabled: boolean;
  onChangePushEnabled: (next: boolean) => void;
}) {
  const devicesQuery = useAlertPushDevices(enabled);
  const deactivateMutation = useDeactivatePushDeviceMutation();
  const devices = (devicesQuery.data?.devices ?? []).filter((d) => d.is_active);

  return (
    <div className="space-y-2.5 rounded-md border border-border p-3 text-xs">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-start gap-2">
          <Smartphone
            className="mt-0.5 size-4 shrink-0 text-ink-muted"
            aria-hidden="true"
          />
          <div>
            <span className="block font-semibold text-ink">
              Thông báo đẩy di động (FinIntel Mobile Push)
            </span>
            <span className="text-ink-muted">
              Gửi thông báo tới tối đa 5 thiết bị iOS / Android đã đăng nhập tài khoản.
            </span>
          </div>
        </div>
        <input
          type="checkbox"
          aria-label="Bật thông báo đẩy di động"
          checked={pushEnabled}
          onChange={(e) => onChangePushEnabled(e.target.checked)}
          className="size-4 accent-primary"
        />
      </div>

      {devices.length === 0 ? (
        <p className="rounded border border-dashed border-border bg-canvas/50 px-2.5 py-2 text-[11px] text-ink-muted">
          Chưa có thiết bị di động nào đăng ký nhận Push cho tài khoản này.
        </p>
      ) : (
        <ul className="space-y-1.5 pt-1" aria-label="Thiết bị nhận thông báo đẩy">
          {devices.map((dev) => {
            const label =
              dev.device_label ||
              (dev.platform === "ios" ? "Thiết bị iOS" : "Thiết bị Android");
            return (
              <li
                key={dev.device_id}
                className="flex items-center justify-between gap-2 rounded border border-border bg-canvas px-2.5 py-1.5"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5">
                    <span className="truncate font-medium text-ink">{label}</span>
                    <Badge className="border border-border bg-surface-muted text-[10px] uppercase text-ink-muted">
                      {dev.platform}
                    </Badge>
                  </div>
                  <div className="text-[11px] text-ink-subtle">
                    Cập nhật: {formatDateVi(dev.updated_at)}
                  </div>
                </div>
                <Button
                  type="button"
                  variant="ghost"
                  size="xs"
                  disabled={deactivateMutation.isPending}
                  aria-label={`Gỡ thiết bị ${label}`}
                  onClick={() => deactivateMutation.mutate(dev.device_id)}
                >
                  <Trash2 className="size-3 text-risk-high" aria-hidden="true" />
                  <span>Gỡ</span>
                </Button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
