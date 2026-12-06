import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { Platform } from "react-native";

import type { ContinuitySheetRef } from "@/components/continuity-sheet";
import { DEFAULT_LAST_TICKER } from "@/context/global-context";

const MAX_RECENT_TICKERS = 6;

export interface OverlayContextValue {
  readonly openContextSheet: () => void;
  readonly closeContextSheet: () => void;
  readonly openCommandSearch: () => void;
  readonly closeCommandSearch: () => void;
  readonly closeAllOverlays: () => void;
  readonly isContextOpen: boolean;
  readonly isSearchOpen: boolean;
}

export interface OverlayControllerContextValue extends OverlayContextValue {
  readonly contextSheetRef: React.RefObject<ContinuitySheetRef | null>;
  readonly searchSheetRef: React.RefObject<ContinuitySheetRef | null>;
  readonly handleContextDismiss: () => void;
  readonly handleSearchDismiss: () => void;
  readonly recentTickers: readonly string[];
  readonly recordRecentTicker: (ticker: string) => void;
}

const OverlayControllerContext = createContext<OverlayControllerContextValue | null>(null);

export interface OverlayProviderProps {
  readonly children: React.ReactNode;
}

export function OverlayProvider({ children }: OverlayProviderProps): React.ReactElement {
  const contextSheetRef = useRef<ContinuitySheetRef | null>(null);
  const searchSheetRef = useRef<ContinuitySheetRef | null>(null);

  const [isContextOpen, setIsContextOpen] = useState(false);
  const [isSearchOpen, setIsSearchOpen] = useState(false);
  const [recentTickers, setRecentTickers] = useState<string[]>([DEFAULT_LAST_TICKER]);

  const isContextOpenRef = useRef(false);
  const isSearchOpenRef = useRef(false);

  const syncContextOpen = useCallback((next: boolean) => {
    isContextOpenRef.current = next;
    setIsContextOpen(next);
  }, []);

  const syncSearchOpen = useCallback((next: boolean) => {
    isSearchOpenRef.current = next;
    setIsSearchOpen(next);
  }, []);

  const openContextSheet = useCallback(() => {
    if (!contextSheetRef.current) return;
    if (isSearchOpenRef.current) {
      syncSearchOpen(false);
      searchSheetRef.current?.dismiss();
    }
    syncContextOpen(true);
    contextSheetRef.current.present();
  }, [syncContextOpen, syncSearchOpen]);

  const closeContextSheet = useCallback(() => {
    syncContextOpen(false);
    contextSheetRef.current?.dismiss();
  }, [syncContextOpen]);

  const openCommandSearch = useCallback(() => {
    if (!searchSheetRef.current) return;
    if (isContextOpenRef.current) {
      syncContextOpen(false);
      contextSheetRef.current?.dismiss();
    }
    syncSearchOpen(true);
    searchSheetRef.current.present();
  }, [syncContextOpen, syncSearchOpen]);

  const closeCommandSearch = useCallback(() => {
    syncSearchOpen(false);
    searchSheetRef.current?.dismiss();
  }, [syncSearchOpen]);

  const closeAllOverlays = useCallback(() => {
    syncContextOpen(false);
    syncSearchOpen(false);
    contextSheetRef.current?.dismiss();
    searchSheetRef.current?.dismiss();
  }, [syncContextOpen, syncSearchOpen]);

  const toggleCommandSearch = useCallback(() => {
    if (isSearchOpenRef.current) {
      closeCommandSearch();
    } else {
      openCommandSearch();
    }
  }, [closeCommandSearch, openCommandSearch]);

  const handleContextDismiss = useCallback(() => {
    syncContextOpen(false);
  }, [syncContextOpen]);

  const handleSearchDismiss = useCallback(() => {
    syncSearchOpen(false);
  }, [syncSearchOpen]);

  const recordRecentTicker = useCallback((rawTicker: string) => {
    const clean = rawTicker.trim().toUpperCase();
    if (!clean) return;
    setRecentTickers((prev) => [clean, ...prev.filter((t) => t !== clean)].slice(0, MAX_RECENT_TICKERS));
  }, []);

  useEffect(() => {
    if (Platform.OS !== "web" || typeof window === "undefined") {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        toggleCommandSearch();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [toggleCommandSearch]);

  const value = useMemo<OverlayControllerContextValue>(
    () => ({
      openContextSheet,
      closeContextSheet,
      openCommandSearch,
      closeCommandSearch,
      closeAllOverlays,
      isContextOpen,
      isSearchOpen,
      contextSheetRef,
      searchSheetRef,
      handleContextDismiss,
      handleSearchDismiss,
      recentTickers,
      recordRecentTicker,
    }),
    [
      openContextSheet,
      closeContextSheet,
      openCommandSearch,
      closeCommandSearch,
      closeAllOverlays,
      isContextOpen,
      isSearchOpen,
      handleContextDismiss,
      handleSearchDismiss,
      recentTickers,
      recordRecentTicker,
    ],
  );

  return React.createElement(OverlayControllerContext.Provider, { value }, children);
}

export function useOptionalOverlays(): OverlayContextValue | null {
  const ctx = useContext(OverlayControllerContext);
  if (!ctx) return null;
  return {
    openContextSheet: ctx.openContextSheet,
    closeContextSheet: ctx.closeContextSheet,
    openCommandSearch: ctx.openCommandSearch,
    closeCommandSearch: ctx.closeCommandSearch,
    closeAllOverlays: ctx.closeAllOverlays,
    isContextOpen: ctx.isContextOpen,
    isSearchOpen: ctx.isSearchOpen,
  };
}

export function useOverlays(): OverlayContextValue {
  const ctx = useOptionalOverlays();
  if (!ctx) {
    throw new Error("useOverlays must be used within an OverlayProvider");
  }
  return ctx;
}

export function useOverlayController(): OverlayControllerContextValue {
  const ctx = useContext(OverlayControllerContext);
  if (!ctx) {
    throw new Error("useOverlayController must be used within an OverlayProvider");
  }
  return ctx;
}
