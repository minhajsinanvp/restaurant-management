"use client";

import { useState, type ReactNode } from "react";

type AdminThumbProps = {
  src?: string | null;
  className?: string;
  /** Shown when there is no photo, or it fails to load (e.g. /media/ 404). */
  fallback: ReactNode;
};

/** Uploaded photo with a placeholder instead of the browser's broken-image icon. */
export function AdminThumb({ src, className, fallback }: AdminThumbProps) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);

  if (!src || failedSrc === src) return <>{fallback}</>;

  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={src}
      alt=""
      className={className}
      loading="lazy"
      decoding="async"
      onError={() => setFailedSrc(src)}
    />
  );
}
