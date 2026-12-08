jest.mock("react-native-worklets", () =>
  require("react-native-worklets/lib/module/mock"),
);

jest.mock(
  "react-native-gesture-handler/src/GestureHandlerRootViewContext",
  () => {
    const React = require("react");
    return {
      __esModule: true,
      default: React.createContext(true),
    };
  },
);

jest.mock(
  "react-native-gesture-handler/lib/module/GestureHandlerRootViewContext",
  () => {
    const React = require("react");
    return {
      __esModule: true,
      default: React.createContext(true),
    };
  },
);

import "react-native-gesture-handler/jestSetup";
import { configure } from "@testing-library/react-native";
import { setUpTests } from "react-native-reanimated";

configure({ defaultIncludeHiddenElements: true });
setUpTests();
