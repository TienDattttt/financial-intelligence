import { Platform, Share } from "react-native";

/**
 * Copies text to clipboard on web when available and falls back to native share sheet
 * on mobile runtimes without adding external native clipboard modules.
 */
export async function copyOrShareText(
  text: string,
  title?: string,
): Promise<"copied" | "shared" | "unavailable"> {
  const cleaned = text.trim();
  if (!cleaned) {
    return "unavailable";
  }

  if (
    typeof navigator !== "undefined" &&
    navigator.clipboard &&
    typeof navigator.clipboard.writeText === "function"
  ) {
    try {
      await navigator.clipboard.writeText(cleaned);
      return "copied";
    } catch {
      // Fall through to Share fallback when clipboard write permission is denied.
    }
  }

  if (Platform.OS !== "web") {
    try {
      await Share.share({
        message: cleaned,
        title,
      });
      return "shared";
    } catch {
      return "unavailable";
    }
  }

  return "unavailable";
}
