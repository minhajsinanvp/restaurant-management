"use client";

import { useId } from "react";

type FloorTableIconProps = {
  name: string;
  seats: number;
  status: "FREE" | "OCCUPIED" | "BILLING" | string;
  hideInnerLabel?: boolean;
};

type Chair = { x: number; y: number; rot: number };

function chairLayout(seats: number): Chair[] {
  const n = Math.min(Math.max(seats, 2), 10);
  const cx = 24;
  const cy = 24;

  if (n === 2) {
    return [
      { x: cx, y: 11, rot: 0 },
      { x: cx, y: 37, rot: 180 },
    ];
  }

  if (n <= 6) {
    const radius = n <= 4 ? 13 : 14;
    return Array.from({ length: n }, (_, i) => {
      const angle = (i / n) * Math.PI * 2 - Math.PI / 2;
      return {
        x: cx + radius * Math.cos(angle),
        y: cy + radius * Math.sin(angle),
        rot: (angle * 180) / Math.PI + 90,
      };
    });
  }

  const longSide = Math.ceil(n / 2);
  const chairs: Chair[] = [];
  const leftX = 12;
  const topY = 13;
  const bottomY = 35;
  const span = 24 / (longSide + 1);

  for (let i = 0; i < longSide; i += 1) {
    chairs.push({ x: leftX + span * (i + 1), y: topY, rot: 0 });
  }
  for (let i = 0; i < n - longSide; i += 1) {
    chairs.push({ x: leftX + span * (i + 1), y: bottomY, rot: 180 });
  }
  return chairs;
}

function tableShape(seats: number) {
  if (seats <= 6) return "round" as const;
  return "rect" as const;
}

function statusTone(status: string) {
  if (status === "FREE") return "free";
  if (status === "BILLING") return "bill";
  return "busy";
}

export function FloorTableIcon({ name, seats, status, hideInnerLabel = false }: FloorTableIconProps) {
  const uid = useId().replace(/:/g, "");
  const chairs = chairLayout(seats);
  const shape = tableShape(seats);
  const tone = statusTone(status);
  const label = name.length > 4 ? name.slice(0, 4) : name;
  const woodId = `fp-wood-${uid}`;
  const shadowId = `fp-shadow-${uid}`;

  return (
    <svg
      className={`fp-table-icon fp-table-icon--${tone} fp-table-icon--${shape}`}
      viewBox="0 0 48 48"
      aria-hidden="true"
    >
      <defs>
        <radialGradient id={woodId} cx="40%" cy="35%" r="65%">
          <stop offset="0%" stopColor="#d4a574" />
          <stop offset="55%" stopColor="#b8895a" />
          <stop offset="100%" stopColor="#9a7048" />
        </radialGradient>
        <filter id={shadowId} x="-20%" y="-20%" width="140%" height="140%">
          <feDropShadow dx="0" dy="1" stdDeviation="0.8" floodColor="#000" floodOpacity="0.18" />
        </filter>
      </defs>

      {chairs.map((chair, i) => (
        <g key={i} transform={`translate(${chair.x} ${chair.y}) rotate(${chair.rot})`}>
          <rect
            className="fp-table-icon-chair"
            x="-4.5"
            y="-3"
            width="9"
            height="6"
            rx="2.5"
          />
          <rect
            className="fp-table-icon-chair-back"
            x="-4"
            y="-5.5"
            width="8"
            height="3"
            rx="1.5"
          />
        </g>
      ))}

      {shape === "round" ? (
        <circle
          className="fp-table-icon-top"
          cx="24"
          cy="24"
          r={seats <= 4 ? 9.5 : 10.5}
          fill={`url(#${woodId})`}
          filter={`url(#${shadowId})`}
        />
      ) : (
        <rect
          className="fp-table-icon-top"
          x="13"
          y="17"
          width="22"
          height="14"
          rx="3.5"
          fill={`url(#${woodId})`}
          filter={`url(#${shadowId})`}
        />
      )}

      <text
        className="fp-table-icon-label"
        x="24"
        y="26"
        textAnchor="middle"
        dominantBaseline="middle"
      >
        {hideInnerLabel ? "" : label}
      </text>
    </svg>
  );
}
