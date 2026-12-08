import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const frontendDir = path.resolve(scriptDir, "..");
const repoRoot = path.resolve(frontendDir, "..");
const exportScript = path.join(repoRoot, "scripts", "export_openapi.py");
const openapiCli = path.join(
  frontendDir,
  "node_modules",
  "openapi-typescript",
  "bin",
  "cli.js",
);
const outputTypes = path.join(frontendDir, "src", "types", "api.generated.ts");
const tempSchema = path.join(os.tmpdir(), `finintel-openapi-${process.pid}.json`);

try {
  execFileSync("uv", ["run", "--no-sync", "python", exportScript, "--output", tempSchema], {
    cwd: repoRoot,
    stdio: "inherit",
  });
  execFileSync(process.execPath, [openapiCli, tempSchema, "-o", outputTypes], {
    cwd: frontendDir,
    stdio: "inherit",
  });
} finally {
  fs.rmSync(tempSchema, { force: true });
}
