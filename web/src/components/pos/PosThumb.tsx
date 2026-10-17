"use client";

import { useEffect, useState } from "react";

import { resolveMediaUrl } from "@/lib/pos/mediaUrl";

type PosThumbProps = {
  src?: string | null;
  /** Letter shown when the image is missing/broken; null renders nothing instead. */
  fallback: string | null;
  className?: string;
  fallbackClassName?: string;
};

/** img with media URL resolve + letter fallback (or nothing) when missing/broken. */
export function PosThumb({
  src,
  fallback,
  className = "",
  fallbackClassName = "",
}: PosThumbProps) {
  const resolved = resolveMediaUrl(src);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    setFailed(false);
  }, [resolved]);

  if (!resolved || failed) {
    if (fallback === null) return null;
    return (
      <span className={`${className} ${fallbackClassName}`.trim()} aria-hidden>
        {fallback}
      </span>
    );
  }

  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      className={className}
      src={resolved}
      alt=""
      loading="lazy"
      decoding="async"
      onError={() => setFailed(true)}
    />
  );
}
