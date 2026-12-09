const { getSentryExpoConfig } = require("@sentry/react-native/metro");
const {
  wrapWithReanimatedMetroConfig,
} = require("react-native-reanimated/metro-config");

const config = getSentryExpoConfig(__dirname, {
  includeWebReplay: false,
  includeWebFeedback: false,
});

// Ensure .wasm assets (used by Skia Web / SQLite Web) are bundled as assets.
if (!config.resolver.assetExts.includes("wasm")) {
  config.resolver.assetExts.push("wasm");
}

const prevGetTransformOptions = config.transformer?.getTransformOptions;

config.transformer = {
  ...config.transformer,
  getTransformOptions: async (...args) => {
    const base =
      typeof prevGetTransformOptions === "function"
        ? await prevGetTransformOptions(...args)
        : {};
    return {
      ...base,
      transform: {
        ...(base?.transform ?? {}),
        experimentalImportSupport: false,
        inlineRequires: true,
      },
    };
  },
};

module.exports = wrapWithReanimatedMetroConfig(config);
