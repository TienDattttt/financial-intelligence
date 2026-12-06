import React, { createContext, useContext, useEffect, useMemo, useState } from "react";
import { AppState, Platform, type AppStateStatus } from "react-native";
import NetInfo, { type NetInfoState, NetInfoStateType } from "@react-native-community/netinfo";
import { focusManager, onlineManager } from "@tanstack/react-query";

export interface NetworkStatus {
  readonly isConnected: boolean;
  readonly isInternetReachable: boolean | null;
  readonly isOnline: boolean;
  readonly isOffline: boolean;
  readonly connectionType: NetInfoStateType | string;
}

const DEFAULT_NETWORK_STATUS: NetworkStatus = {
  isConnected: true,
  isInternetReachable: true,
  isOnline: true,
  isOffline: false,
  connectionType: NetInfoStateType.unknown,
};

function toNetworkStatus(state: NetInfoState): NetworkStatus {
  const isConnected = state.isConnected ?? true;
  const isInternetReachable = state.isInternetReachable ?? null;
  const isOnline = Boolean(isConnected && isInternetReachable !== false);
  return {
    isConnected,
    isInternetReachable,
    isOnline,
    isOffline: !isOnline,
    connectionType: state.type ?? NetInfoStateType.unknown,
  };
}

const NetworkContext = createContext<NetworkStatus | null>(null);

export interface NetworkProviderProps {
  children: React.ReactNode;
}

export function NetworkProvider({ children }: NetworkProviderProps): React.ReactElement {
  const [status, setStatus] = useState<NetworkStatus>(DEFAULT_NETWORK_STATUS);

  useEffect(() => {
    let active = true;

    const applyState = (state: NetInfoState) => {
      if (!active) return;
      const next = toNetworkStatus(state);
      setStatus(next);
      onlineManager.setOnline(next.isOnline);
    };

    const unsubscribe = NetInfo.addEventListener(applyState);

    NetInfo.fetch()
      .then(applyState)
      .catch(() => {
        // Keep optimistic default online state if initial NetInfo probe fails.
      });

    return () => {
      active = false;
      unsubscribe();
    };
  }, []);

  useEffect(() => {
    if (Platform.OS === "web") {
      return;
    }

    focusManager.setFocused(AppState.currentState === "active");

    const subscription = AppState.addEventListener("change", (nextState: AppStateStatus) => {
      focusManager.setFocused(nextState === "active");
    });

    return () => {
      subscription.remove();
    };
  }, []);

  const value = useMemo<NetworkStatus>(() => status, [status]);

  return React.createElement(NetworkContext.Provider, { value }, children);
}

export function useNetworkStatus(): NetworkStatus {
  const ctx = useContext(NetworkContext);
  if (!ctx) {
    throw new Error("useNetworkStatus must be used within a NetworkProvider");
  }
  return ctx;
}
