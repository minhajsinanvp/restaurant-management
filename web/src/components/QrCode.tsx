"use client";

import { useMemo } from "react";

import { encodeQr, qrSvgPath } from "@/lib/qr";

type Props = {
  value: string;
  /** Rendered width/height in CSS pixels (or any CSS length via className). */
  size?: number;
  label: string;
  className?: string;
};

/** Crisp SVG QR code (black on white, 4-module quiet zone) — prints well on thermal paper. */
export function QrCode({ value, size = 160, label, className }: Props) {
  const qr = useMemo(() => {
    try {
      return encodeQr(value);
    } catch {
      return null;
    }
  }, [value]);
  if (!qr) return null;
  const dim = qr.size + 8;
  return (
    <svg
      className={className}
      width={size}
      height={size}
      viewBox={`0 0 ${dim} ${dim}`}
      role="img"
      aria-label={label}
      shapeRendering="crispEdges"
      data-qr-value={value}
    >
      <rect width={dim} height={dim} fill="#fff" />
      <path d={qrSvgPath(qr)} fill="#000" />
    </svg>
  );
}
