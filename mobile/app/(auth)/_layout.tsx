import React from "react";
import { Stack } from "expo-router/stack";

export default function AuthGroupLayout(): React.ReactElement {
  return <Stack screenOptions={{ headerShown: false }} />;
}
