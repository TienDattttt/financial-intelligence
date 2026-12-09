import * as fs from "node:fs";
import * as path from "node:path";
import { fileURLToPath } from "node:url";

const BUNDLE_ID = "vn.finintel.mobile";
const PLACEHOLDER_TEAM_ID = "TEAM_ID_PENDING";
const PLACEHOLDER_ANDROID_SHA256 =
  "00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00";

const IOS_TEAM_ID_RE = /^[A-Z0-9]{10}$/;
const ANDROID_SHA256_RE = /^([0-9A-F]{2}:){31}[0-9A-F]{2}$/;

const SCOPED_PATHS = [
  "/companies/*",
  "/auth/reset-password*",
  "/alerts*",
  "/investigations*",
];

export function validateIosTeamId(raw) {
  const cleaned = String(raw ?? "").trim().toUpperCase();
  if (!IOS_TEAM_ID_RE.test(cleaned) || cleaned === PLACEHOLDER_TEAM_ID) {
    throw new Error(
      `Invalid FININTEL_IOS_TEAM_ID "${raw}": expected a 10-character alphanumeric Apple Developer Team ID (never placeholder "${PLACEHOLDER_TEAM_ID}").`,
    );
  }
  return cleaned;
}

export function validateAndroidSha256List(raw) {
  const parts = String(raw ?? "")
    .split(",")
    .map((item) => item.trim().toUpperCase())
    .filter(Boolean);
  if (parts.length === 0) {
    throw new Error(
      "Invalid FININTEL_ANDROID_CERT_SHA256: at least one 32-byte colon-separated SHA-256 certificate fingerprint is required.",
    );
  }
  for (const fp of parts) {
    if (!ANDROID_SHA256_RE.test(fp)) {
      throw new Error(
        `Invalid FININTEL_ANDROID_CERT_SHA256 "${fp}": expected 32 colon-separated hex bytes (AA:BB:...:FF).`,
      );
    }
    if (fp === PLACEHOLDER_ANDROID_SHA256) {
      throw new Error(
        "Invalid FININTEL_ANDROID_CERT_SHA256: all-zero placeholder 00:00:...:00 is not valid for production App Links.",
      );
    }
  }
  return Array.from(new Set(parts));
}

export function buildAasaPayload(teamId) {
  const appId = `${teamId}.${BUNDLE_ID}`;
  return {
    applinks: {
      apps: [],
      details: [
        {
          appID: appId,
          appIDs: [appId],
          paths: [...SCOPED_PATHS],
          components: [
            {
              "/": "/companies/*",
              comment:
                "Deep link to company financial risk workspace; replace TEAM_ID_PENDING with Apple Developer Team ID via EAS before Store submission.",
            },
            {
              "/": "/auth/reset-password*",
              comment: "Deep link to password reset flow in FinIntel Mobile.",
            },
            {
              "/": "/alerts*",
              comment:
                "Deep link to alerts inbox and rules; /privacy and /account-deletion remain Web-only.",
            },
            {
              "/": "/investigations*",
              comment:
                "Deep link to V4 Forensic Early-Warning Agent investigation detail screen.",
            },
          ],
        },
      ],
    },
  };
}

export function buildAssetLinksPayload(fingerprints) {
  return [
    {
      relation: ["delegate_permission/common.handle_all_urls"],
      target: {
        namespace: "android_app",
        package_name: BUNDLE_ID,
        sha256_cert_fingerprints: [...fingerprints],
      },
    },
  ];
}

export function syncWellKnownFiles(options = {}) {
  const env = options.env ?? process.env;
  const scriptDir = path.dirname(fileURLToPath(import.meta.url));
  const wellKnownDir =
    options.wellKnownDir ?? path.resolve(scriptDir, "../public/.well-known");
  const requireProduction = Boolean(options.requireProduction);

  const aasaPath = path.join(wellKnownDir, "apple-app-site-association");
  const assetLinksPath = path.join(wellKnownDir, "assetlinks.json");

  const rawTeamId = (env.FININTEL_IOS_TEAM_ID ?? "").trim();
  const rawShaList = (env.FININTEL_ANDROID_CERT_SHA256 ?? "").trim();

  let wroteAasa = false;
  let wroteAssetLinks = false;

  if (rawTeamId) {
    const validTeamId = validateIosTeamId(rawTeamId);
    fs.mkdirSync(wellKnownDir, { recursive: true });
    fs.writeFileSync(
      aasaPath,
      `${JSON.stringify(buildAasaPayload(validTeamId), null, 2)}\n`,
      "utf8",
    );
    wroteAasa = true;
  }

  if (rawShaList) {
    const validFingerprints = validateAndroidSha256List(rawShaList);
    fs.mkdirSync(wellKnownDir, { recursive: true });
    fs.writeFileSync(
      assetLinksPath,
      `${JSON.stringify(buildAssetLinksPayload(validFingerprints), null, 2)}\n`,
      "utf8",
    );
    wroteAssetLinks = true;
  }

  const aasaData = JSON.parse(fs.readFileSync(aasaPath, "utf8"));
  const appId = String(aasaData?.applinks?.details?.[0]?.appID ?? "");
  const teamId = appId.endsWith(`.${BUNDLE_ID}`)
    ? appId.slice(0, -(BUNDLE_ID.length + 1))
    : "";

  const assetLinksData = JSON.parse(fs.readFileSync(assetLinksPath, "utf8"));
  const fingerprints = Array.isArray(
    assetLinksData?.[0]?.target?.sha256_cert_fingerprints,
  )
    ? assetLinksData[0].target.sha256_cert_fingerprints.map(String)
    : [];

  if (requireProduction) {
    if (!teamId || teamId === PLACEHOLDER_TEAM_ID || !IOS_TEAM_ID_RE.test(teamId)) {
      throw new Error(
        `Release check failed: FININTEL_IOS_TEAM_ID is required because apple-app-site-association still contains "${teamId || PLACEHOLDER_TEAM_ID}".`,
      );
    }
    if (
      fingerprints.length === 0 ||
      fingerprints.some(
        (fp) =>
          fp === PLACEHOLDER_ANDROID_SHA256 || !ANDROID_SHA256_RE.test(fp.toUpperCase()),
      )
    ) {
      throw new Error(
        "Release check failed: FININTEL_ANDROID_CERT_SHA256 is required because assetlinks.json still contains placeholder 00:00:...:00.",
      );
    }
  }

  return { wroteAasa, wroteAssetLinks, teamId, fingerprints };
}

const isCliEntry =
  process.argv[1] &&
  path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url));

if (isCliEntry) {
  const requireProduction = process.argv.includes("--require-production");
  try {
    syncWellKnownFiles({ requireProduction });
  } catch (err) {
    console.error(err instanceof Error ? err.message : String(err));
    process.exit(1);
  }
}
