/**
 * Modular Apache ECharts 6 entrypoint (tree-shaken).
 * Registers only the 7 chart types and components actually used across FinIntel,
 * cutting the client ECharts bundle by ~50-60% compared to `import * as echarts from "echarts"`.
 */
import * as echarts from "echarts/core";
import {
  BarChart,
  BoxplotChart,
  CustomChart,
  LineChart,
  RadarChart,
  ScatterChart,
  TreemapChart,
} from "echarts/charts";
import {
  AxisPointerComponent,
  DataZoomComponent,
  DataZoomInsideComponent,
  DataZoomSliderComponent,
  GraphicComponent,
  GridComponent,
  LegendComponent,
  MarkAreaComponent,
  MarkLineComponent,
  MarkPointComponent,
  RadarComponent,
  TitleComponent,
  TooltipComponent,
} from "echarts/components";
import { LabelLayout, LegacyGridContainLabel } from "echarts/features";
import { CanvasRenderer } from "echarts/renderers";

echarts.use([
  LineChart,
  BarChart,
  ScatterChart,
  TreemapChart,
  RadarChart,
  BoxplotChart,
  CustomChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  DataZoomComponent,
  DataZoomInsideComponent,
  DataZoomSliderComponent,
  MarkLineComponent,
  MarkPointComponent,
  MarkAreaComponent,
  AxisPointerComponent,
  RadarComponent,
  TitleComponent,
  GraphicComponent,
  LabelLayout,
  LegacyGridContainLabel,
  CanvasRenderer,
]);

export { echarts };
export type { ECharts, EChartsCoreOption } from "echarts/core";
