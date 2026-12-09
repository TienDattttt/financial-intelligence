import React from "react";
import { Redirect } from "expo-router";

export default function AuthLoginRedirectRoute(): React.ReactElement {
  return <Redirect href="/(auth)/login" />;
}
