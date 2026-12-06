import fs from "node:fs";
import path from "node:path";

const MOBILE_ROOT = path.resolve(__dirname, "..");
const SCAN_ROOTS = [path.join(MOBILE_ROOT, "src"), path.join(MOBILE_ROOT, "app")];

function collectSourceFiles(dir: string): string[] {
  if (!fs.existsSync(dir)) return [];
  const out: string[] = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      out.push(...collectSourceFiles(full));
    } else if (/\.(ts|tsx)$/.test(entry.name)) {
      out.push(full);
    }
  }
  return out;
}

function toRel(absPath: string): string {
  return path.relative(MOBILE_ROOT, absPath).replace(/\\/g, "/");
}

function isExcludedFromTokenAudit(relPath: string): boolean {
  return (
    relPath.startsWith("src/theme/") ||
    relPath.endsWith("/tear-sheet-html.ts") ||
    relPath === "tear-sheet-html.ts" ||
    relPath.endsWith(".generated.ts")
  );
}

function extractPressableTags(code: string): { line: number; tag: string }[] {
  const tags: { line: number; tag: string }[] = [];
  const regex = /<Pressable\b/g;
  let match: RegExpExecArray | null;
  while ((match = regex.exec(code)) !== null) {
    const start = match.index;
    let i = start + "<Pressable".length;
    let braceDepth = 0;
    let quote: string | null = null;
    while (i < code.length) {
      const ch = code[i];
      if (quote) {
        if (ch === "\\") {
          i += 2;
          continue;
        }
        if (ch === quote) {
          quote = null;
        }
        i++;
        continue;
      }
      if (ch === '"' || ch === "'" || ch === "`") {
        quote = ch;
        i++;
        continue;
      }
      if (ch === "{") {
        braceDepth++;
        i++;
        continue;
      }
      if (ch === "}") {
        if (braceDepth > 0) braceDepth--;
        i++;
        continue;
      }
      if (ch === ">" && braceDepth === 0) {
        const line = code.slice(0, start).split(/\r?\n/).length;
        tags.push({ line, tag: code.slice(start, i + 1) });
        break;
      }
      i++;
    }
  }
  return tags;
}

const ALL_SOURCE_FILES = SCAN_ROOTS.flatMap(collectSourceFiles)
  .map((abs) => ({ abs, rel: toRel(abs) }))
  .filter(({ rel }) => !isExcludedFromTokenAudit(rel));

describe("Design-system mechanical audit (expo-design-system / native-slop)", () => {
  it("contains zero hardcoded hex colors outside src/theme and tear-sheet-html.ts", () => {
    const violations: string[] = [];
    for (const { abs, rel } of ALL_SOURCE_FILES) {
      const lines = fs.readFileSync(abs, "utf8").split(/\r?\n/);
      lines.forEach((line, idx) => {
        if (/#[0-9a-fA-F]{3,8}\b/.test(line)) {
          violations.push(`${rel}:${idx + 1}: ${line.trim()}`);
        }
      });
    }
    expect(violations).toEqual([]);
  });

  it("contains zero legacy shadow or elevation style props (must use boxShadow)", () => {
    const violations: string[] = [];
    const shadowPattern = /\b(?:shadowColor|shadowOffset|shadowOpacity|shadowRadius|elevation):/;
    for (const { abs, rel } of ALL_SOURCE_FILES) {
      const lines = fs.readFileSync(abs, "utf8").split(/\r?\n/);
      lines.forEach((line, idx) => {
        if (shadowPattern.test(line)) {
          violations.push(`${rel}:${idx + 1}: ${line.trim()}`);
        }
      });
    }
    expect(violations).toEqual([]);
  });

  it("contains zero Dimensions.get calls (must use useWindowDimensions)", () => {
    const violations: string[] = [];
    for (const { abs, rel } of ALL_SOURCE_FILES) {
      const lines = fs.readFileSync(abs, "utf8").split(/\r?\n/);
      lines.forEach((line, idx) => {
        if (/\bDimensions\.get\b/.test(line)) {
          violations.push(`${rel}:${idx + 1}: ${line.trim()}`);
        }
      });
    }
    expect(violations).toEqual([]);
  });

  it("contains zero SafeAreaView imports from react-native", () => {
    const violations: string[] = [];
    const importRegex = /import\s*\{[^}]*\bSafeAreaView\b[^}]*\}\s*from\s*["']react-native["']/;
    for (const { abs, rel } of ALL_SOURCE_FILES) {
      const content = fs.readFileSync(abs, "utf8");
      if (importRegex.test(content)) {
        violations.push(rel);
      }
    }
    expect(violations).toEqual([]);
  });

  it("contains zero legacy Touchable* components (must use Pressable)", () => {
    const violations: string[] = [];
    const touchableRegex = /\bTouchable(?:Opacity|Highlight|WithoutFeedback)\b/;
    for (const { abs, rel } of ALL_SOURCE_FILES) {
      const lines = fs.readFileSync(abs, "utf8").split(/\r?\n/);
      lines.forEach((line, idx) => {
        if (touchableRegex.test(line)) {
          violations.push(`${rel}:${idx + 1}: ${line.trim()}`);
        }
      });
    }
    expect(violations).toEqual([]);
  });

  it("requires accessibilityRole and accessibilityLabel on every <Pressable> element", () => {
    const violations: string[] = [];
    for (const { abs, rel } of ALL_SOURCE_FILES) {
      if (!rel.endsWith(".tsx")) continue;
      const content = fs.readFileSync(abs, "utf8");
      for (const { line, tag } of extractPressableTags(content)) {
        const missing: string[] = [];
        if (!/\baccessibilityRole\b/.test(tag)) missing.push("accessibilityRole");
        if (!/\baccessibilityLabel\b/.test(tag)) missing.push("accessibilityLabel");
        if (missing.length > 0) {
          violations.push(`${rel}:${line} (missing ${missing.join(", ")})`);
        }
      }
    }
    expect(violations).toEqual([]);
  });

  it("sets keyboardShouldPersistTaps on screen files combining ScrollView and TextInput", () => {
    const violations: string[] = [];
    for (const { abs, rel } of ALL_SOURCE_FILES) {
      if (!rel.endsWith(".tsx")) continue;
      if (!rel.startsWith("src/screens/") && !rel.startsWith("app/")) continue;
      const content = fs.readFileSync(abs, "utf8");
      if (/<(?:ContinuitySheet)?ScrollView\b/.test(content) && /<(?:ContinuitySheet)?TextInput\b/.test(content)) {
        if (!/\bkeyboardShouldPersistTaps\b/.test(content)) {
          violations.push(rel);
        }
      }
    }
    expect(violations).toEqual([]);
  });

  it("contains zero raw non-pill borderRadius numeric literals outside theme", () => {
    const violations: string[] = [];
    const rawRadiusRegex = /\bborderRadius:\s*(?!999\b|9999\b)\d+(?:\.\d+)?\b/;
    for (const { abs, rel } of ALL_SOURCE_FILES) {
      const lines = fs.readFileSync(abs, "utf8").split(/\r?\n/);
      lines.forEach((line, idx) => {
        if (rawRadiusRegex.test(line)) {
          violations.push(`${rel}:${idx + 1}: ${line.trim()}`);
        }
      });
    }
    expect(violations).toEqual([]);
  });

  it("requires an explicit // optical: annotation for any raw numeric fontSize literal", () => {
    const violations: string[] = [];
    const rawFontSizeRegex = /\bfontSize:\s*\d+(?:\.\d+)?\b/;
    for (const { abs, rel } of ALL_SOURCE_FILES) {
      const lines = fs.readFileSync(abs, "utf8").split(/\r?\n/);
      lines.forEach((line, idx) => {
        if (rawFontSizeRegex.test(line)) {
          const prevLine = idx > 0 ? lines[idx - 1] : "";
          const hasOpticalComment = /\/\/\s*optical:/.test(line) || /\/\/\s*optical:/.test(prevLine);
          if (!hasOpticalComment) {
            violations.push(`${rel}:${idx + 1}: ${line.trim()}`);
          }
        }
      });
    }
    expect(violations).toEqual([]);
  });
});
