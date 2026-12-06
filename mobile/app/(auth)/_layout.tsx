import React from "react";
import { Stack } from "expo-router/stack";

export const unstable_settings = {
  anchor: "login",
};

export default function AuthGroupLayout(): React.ReactElement {
  return (
    <Stack
      screenOptions={{
        headerShown: false,
        animationTypeForReplace: "pop",
      }}
    />
  );
}
