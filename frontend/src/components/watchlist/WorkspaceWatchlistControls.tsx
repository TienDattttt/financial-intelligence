"use client";

import { Select } from "@/components/ui/primitives";
import type { useWatchlistWorkspace } from "@/hooks/use-auth-workspace";

type Workspace = ReturnType<typeof useWatchlistWorkspace>;

export function WorkspaceWatchlistStatus({ workspace }: { workspace: Workspace }) {
  if (!workspace.error && workspace.isReady) return null;
  return (
    <span role={workspace.error ? "alert" : "status"} className="text-xs text-ink-muted">
      {workspace.error ?? "Đang tải danh sách theo dõi…"}
      {workspace.error && !workspace.isReady ? (
        <button type="button" className="ml-1 underline underline-offset-2" onClick={() => void workspace.retry()}>
          Thử lại
        </button>
      ) : null}
    </span>
  );
}

export function WorkspaceWatchlistSelect({ lists, selectedId, onSelect }: {
  lists: Workspace["serverWatchlists"];
  selectedId: string | undefined;
  onSelect: (id: string) => void;
}) {
  if (!lists.length) return null;
  return (
    <label className="flex items-center gap-2 text-ink-muted">
      Danh mục
      <Select value={selectedId ?? ""} onChange={(event) => onSelect(event.target.value)}>
        {lists.map((list) => <option key={list.watchlist_id} value={list.watchlist_id}>{list.name}</option>)}
      </Select>
    </label>
  );
}
