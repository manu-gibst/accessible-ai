'use client';

interface PageOutlineProps {
  /** Four corners as fractions of the checked frame (x, y), clockwise. */
  corners: [number, number][];
  /** Natural size of the frame being shown (image or video). */
  mediaWidth: number;
  mediaHeight: number;
  /** Size of the box the frame is drawn in with `object-fit: cover`. */
  boxWidth: number;
  boxHeight: number;
}

/**
 * Green outline of the detected paper page, drawn over a live preview. The preview fills its
 * box with `object-fit: cover`, so the frame is scaled to the larger side and cropped; the
 * corners are mapped the same way so the outline sits on the page.
 */
export function PageOutline({ corners, mediaWidth, mediaHeight, boxWidth, boxHeight }: PageOutlineProps) {
  if (!mediaWidth || !mediaHeight || !boxWidth || !boxHeight || corners.length !== 4) return null;
  const scale = Math.max(boxWidth / mediaWidth, boxHeight / mediaHeight);
  const offsetX = (boxWidth - mediaWidth * scale) / 2;
  const offsetY = (boxHeight - mediaHeight * scale) / 2;
  const points = corners.map(([x, y]) => [offsetX + x * mediaWidth * scale, offsetY + y * mediaHeight * scale]);
  const polygon = points.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(' ');
  return (
    <svg
      aria-hidden="true"
      data-testid="page-outline"
      width={boxWidth}
      height={boxHeight}
      viewBox={`0 0 ${boxWidth} ${boxHeight}`}
      className="pointer-events-none absolute inset-0"
    >
      {/* A dark line under the green one keeps the outline visible on a white page. */}
      <polygon points={polygon} fill="none" stroke="#052E16" strokeWidth={8} strokeLinejoin="round" />
      <polygon
        points={polygon}
        fill="rgba(34,197,94,0.14)"
        stroke="#22C55E"
        strokeWidth={4}
        strokeLinejoin="round"
      />
      {points.map(([x, y], index) => (
        <circle key={index} cx={x} cy={y} r={7} fill="#22C55E" stroke="#052E16" strokeWidth={2} />
      ))}
    </svg>
  );
}
