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

export interface OverlayActionsValue {
  readonly openContextSheet: () => void;
  readonly closeContextSheet: () => void;
  readonly openCommandSearch: () => void;
  readonly closeCommandSearch: () => void;
  readonly closeAllOverlays: () => void;
  readonly recordRecentTicker: (ticker: string) => void;
}

export interface OverlayStateValue {
  readonly isContextOpen: boolean;
  readonly isSearchOpen: boolean;
  readonly recentTickers: readonly string[];
}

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

interface OverlayInternalActionsValue extends OverlayActionsValue {
  readonly contextSheetRef: React.RefObject<ContinuitySheetRef | null>;
  readonly searchSheetRef: React.RefObject<ContinuitySheetRef | null>;
  readonly handleContextDismiss: () => void;
  readonly handleSearchDismiss: () => void;
}

const OverlayActionsContext = createContext<OverlayInternalActionsValue | null>(null);
const OverlayStateContext = createContext<OverlayStateValue | null>(null);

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
    setRecentTickers((prev) =>
      [clean, ...prev.filter((t) => t !== clean)].slice(0, MAX_RECENT_TICKERS),
    );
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

  const actionsValue = useMemo<OverlayInternalActionsValue>(
    () => ({
      openContextSheet,
      closeContextSheet,
      openCommandSearch,
      closeCommandSearch,
      closeAllOverlays,
      recordRecentTicker,
      contextSheetRef,
      searchSheetRef,
      handleContextDismiss,
      handleSearchDismiss,
    }),
    [
      openContextSheet,
      closeContextSheet,
      openCommandSearch,
      closeCommandSearch,
      closeAllOverlays,
      recordRecentTicker,
      handleContextDismiss,
      handleSearchDismiss,
    ],
  );

  const stateValue = useMemo<OverlayStateValue>(
    () => ({
      isContextOpen,
      isSearchOpen,
      recentTickers,
    }),
    [isContextOpen, isSearchOpen, recentTickers],
  );

  return React.createElement(
    OverlayActionsContext.Provider,
    { value: actionsValue },
    React.createElement(OverlayStateContext.Provider, { value: stateValue }, children),
  );
}

export function useOptionalOverlayActions(): OverlayActionsValue | null {
  return useContext(OverlayActionsContext);
}

export function useOverlayActions(): OverlayActionsValue {
  const actions = useOptionalOverlayActions();
  if (!actions) {
    throw new Error("useOverlayActions must be used within an OverlayProvider");
  }
  return actions;
}

export function useOptionalOverlays(): OverlayContextValue | null {
  const actions = useContext(OverlayActionsContext);
  const state = useContext(OverlayStateContext);

  return useMemo(() => {
    if (!actions || !state) return null;
    return {
      openContextSheet: actions.openContextSheet,
      closeContextSheet: actions.closeContextSheet,
      openCommandSearch: actions.openCommandSearch,
      closeCommandSearch: actions.closeCommandSearch,
      closeAllOverlays: actions.closeAllOverlays,
      isContextOpen: state.isContextOpen,
      isSearchOpen: state.isSearchOpen,
    };
  }, [actions, state]);
}

export function useOverlays(): OverlayContextValue {
  const ctx = useOptionalOverlays();
  if (!ctx) {
    throw new Error("useOverlays must be used within an OverlayProvider");
  }
  return ctx;
}

export function useOverlayController(): OverlayControllerContextValue {
  const actions = useContext(OverlayActionsContext);
  const state = useContext(OverlayStateContext);

  if (!actions || !state) {
    throw new Error("useOverlayController must be used within an OverlayProvider");
  }

  return useMemo(
    () => ({
      openContextSheet: actions.openContextSheet,
      closeContextSheet: actions.closeContextSheet,
      openCommandSearch: actions.openCommandSearch,
      closeCommandSearch: actions.closeCommandSearch,
      closeAllOverlays: actions.closeAllOverlays,
      isContextOpen: state.isContextOpen,
      isSearchOpen: state.isSearchOpen,
      contextSheetRef: actions.contextSheetRef,
      searchSheetRef: actions.searchSheetRef,
      handleContextDismiss: actions.handleContextDismiss,
      handleSearchDismiss: actions.handleSearchDismiss,
      recentTickers: state.recentTickers,
      recordRecentTicker: actions.recordRecentTicker,
    }),
    [actions, state],
  );
}
