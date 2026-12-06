import * as Haptics from "expo-haptics";

export async function triggerTabSwitchHaptic(): Promise<void> {
  try {
    await Haptics.selectionAsync();
  } catch {
    // Ignore unsupported haptic hardware or simulator errors.
  }
}

export async function triggerFilterToggleHaptic(): Promise<void> {
  try {
    await Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light);
  } catch {
    // Ignore unsupported haptic hardware or simulator errors.
  }
}

export async function triggerPrimaryActionHaptic(): Promise<void> {
  try {
    await Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium);
  } catch {
    // Ignore unsupported haptic hardware or simulator errors.
  }
}

export async function triggerDestructiveWarningHaptic(): Promise<void> {
  try {
    await Haptics.notificationAsync(Haptics.NotificationFeedbackType.Warning);
  } catch {
    // Ignore unsupported haptic hardware or simulator errors.
  }
}

export async function triggerSuccessHaptic(): Promise<void> {
  try {
    await Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
  } catch {
    // Ignore unsupported haptic hardware or simulator errors.
  }
}

export async function triggerErrorHaptic(): Promise<void> {
  try {
    await Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error);
  } catch {
    // Ignore unsupported haptic hardware or simulator errors.
  }
}
