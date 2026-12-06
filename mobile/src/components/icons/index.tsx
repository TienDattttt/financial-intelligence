import React from "react";
import Svg, { Circle, Path, Rect } from "react-native-svg";

export interface VectorIconProps {
  readonly size?: number;
  readonly color: string;
  readonly strokeWidth?: number;
}

export function OverviewIcon({
  size = 20,
  color,
  strokeWidth = 1.8,
}: VectorIconProps): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Rect x={3.5} y={3.5} width={7} height={7} rx={1.5} stroke={color} strokeWidth={strokeWidth} />
      <Rect x={13.5} y={3.5} width={7} height={7} rx={1.5} stroke={color} strokeWidth={strokeWidth} />
      <Rect x={3.5} y={13.5} width={7} height={7} rx={1.5} stroke={color} strokeWidth={strokeWidth} />
      <Rect x={13.5} y={13.5} width={7} height={7} rx={1.5} stroke={color} strokeWidth={strokeWidth} />
    </Svg>
  );
}

export function ScreenerIcon({
  size = 20,
  color,
  strokeWidth = 1.8,
}: VectorIconProps): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Rect x={3.5} y={4.5} width={17} height={15} rx={2} stroke={color} strokeWidth={strokeWidth} />
      <Path
        d="M3.5 9.5h17M9.5 9.5v10M13 13.5h4M13 16.5h4"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinecap="round"
      />
    </Svg>
  );
}

export function CompanyIcon({
  size = 20,
  color,
  strokeWidth = 1.8,
}: VectorIconProps): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M4.5 20V5.5a1.5 1.5 0 0 1 1.5-1.5h7a1.5 1.5 0 0 1 1.5 1.5V20M14.5 10h3.5A1.5 1.5 0 0 1 19.5 11.5V20M3 20h18"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <Path
        d="M8 8h2.5M8 12h2.5M8 16h2.5"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinecap="round"
      />
    </Svg>
  );
}

export function WatchlistIcon({
  size = 20,
  color,
  strokeWidth = 1.8,
}: VectorIconProps): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M6.5 4.5h11a1 1 0 0 1 1 1v14.5l-6.5-4-6.5 4V5.5a1 1 0 0 1 1-1z"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinejoin="round"
      />
    </Svg>
  );
}

export function MoreIcon({
  size = 20,
  color,
  strokeWidth = 1.8,
}: VectorIconProps): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M4.5 7h15M4.5 12h15M4.5 17h15"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinecap="round"
      />
    </Svg>
  );
}

export function SearchIcon({
  size = 20,
  color,
  strokeWidth = 1.8,
}: VectorIconProps): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Circle cx={10.5} cy={10.5} r={6.5} stroke={color} strokeWidth={strokeWidth} />
      <Path
        d="M15.5 15.5L20 20"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinecap="round"
      />
    </Svg>
  );
}

export function BellIcon({
  size = 20,
  color,
  strokeWidth = 1.8,
}: VectorIconProps): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M6.5 15.5V10a5.5 5.5 0 0 1 11 0v5.5l1.5 2H5l1.5-2z"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinejoin="round"
      />
      <Path
        d="M9.8 18.5a2.4 2.4 0 0 0 4.4 0"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinecap="round"
      />
    </Svg>
  );
}

export function SlidersIcon({
  size = 20,
  color,
  strokeWidth = 1.8,
}: VectorIconProps): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M4 7h10M18 7h2M4 12h3M11 12h9M4 17h12M20 17h0"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinecap="round"
      />
      <Circle cx={16} cy={7} r={2} stroke={color} strokeWidth={strokeWidth} />
      <Circle cx={9} cy={12} r={2} stroke={color} strokeWidth={strokeWidth} />
      <Circle cx={18} cy={17} r={2} stroke={color} strokeWidth={strokeWidth} />
    </Svg>
  );
}

export function ChevronDownIcon({
  size = 16,
  color,
  strokeWidth = 1.8,
}: VectorIconProps): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M6 9l6 6 6-6"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </Svg>
  );
}

export function ChevronRightIcon({
  size = 16,
  color,
  strokeWidth = 1.8,
}: VectorIconProps): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M9 6l6 6-6 6"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </Svg>
  );
}

export function ArrowLeftIcon({
  size = 20,
  color,
  strokeWidth = 1.8,
}: VectorIconProps): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M19 12H5M11 6l-6 6 6 6"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </Svg>
  );
}

export function CheckCircleIcon({
  size = 18,
  color,
  strokeWidth = 1.8,
}: VectorIconProps): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Circle cx={12} cy={12} r={9} stroke={color} strokeWidth={strokeWidth} />
      <Path
        d="M8.5 12.2l2.4 2.4 4.8-5"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </Svg>
  );
}

export function AlertTriangleIcon({
  size = 18,
  color,
  strokeWidth = 1.8,
}: VectorIconProps): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M12 3.5L2.8 19.5h18.4L12 3.5z"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinejoin="round"
      />
      <Path
        d="M12 9.5v4.2M12 16.8h.01"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinecap="round"
      />
    </Svg>
  );
}

export function FileCheckIcon({
  size = 18,
  color,
  strokeWidth = 1.8,
}: VectorIconProps): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M14 3.5H6.5A1.5 1.5 0 0 0 5 5v14a1.5 1.5 0 0 0 1.5 1.5h11A1.5 1.5 0 0 0 19 19V8.5L14 3.5z"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinejoin="round"
      />
      <Path
        d="M14 3.5v5h5M9.5 14.5l1.8 1.8 3.5-3.6"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </Svg>
  );
}

export function ShieldLockIcon({
  size = 20,
  color,
  strokeWidth = 1.8,
}: VectorIconProps): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M12 2.8L4.5 6v5.6c0 4.8 3.2 9.2 7.5 10.6 4.3-1.4 7.5-5.8 7.5-10.6V6L12 2.8z"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinejoin="round"
      />
      <Rect x={9} y={11.5} width={6} height={5} rx={1} stroke={color} strokeWidth={strokeWidth} />
      <Path
        d="M10.2 11.5V10a1.8 1.8 0 0 1 3.6 0v1.5"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinecap="round"
      />
    </Svg>
  );
}

export function CloseIcon({
  size = 18,
  color,
  strokeWidth = 1.8,
}: VectorIconProps): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M6.5 6.5l11 11M17.5 6.5l-11 11"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinecap="round"
      />
    </Svg>
  );
}

export function EyeToggleIcon({
  size = 18,
  color,
  strokeWidth = 1.8,
  visible,
}: VectorIconProps & { readonly visible: boolean }): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M2.5 12s3.5-6.5 9.5-6.5S21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinejoin="round"
      />
      <Circle cx={12} cy={12} r={2.8} stroke={color} strokeWidth={strokeWidth} />
      {!visible ? (
        <Path
          d="M4.5 19.5L19.5 4.5"
          stroke={color}
          strokeWidth={strokeWidth}
          strokeLinecap="round"
        />
      ) : null}
    </Svg>
  );
}

export function CheckMarkIcon({
  size = 14,
  color,
  strokeWidth = 1.8,
}: VectorIconProps): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M5 12.5l4.5 4.5L19.5 7"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </Svg>
  );
}
