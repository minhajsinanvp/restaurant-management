"use client";

import { useLayoutEffect, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

/**
 * Puts a page's filters in the shell's page heading, to the right of the title and
 * description (AdminShell renders an empty `.admin-page-heading-tools` slot). Without the
 * slot (page rendered outside the shell) the filters stay in place.
 */
export function AdminHeadingTools({ children }: { children: ReactNode }) {
  // undefined = not looked yet (first paint), null = no slot.
  const [slot, setSlot] = useState<HTMLElement | null | undefined>(undefined);

  useLayoutEffect(() => {
    setSlot(document.querySelector<HTMLElement>(".admin-page-heading-tools"));
  }, []);

  if (slot === undefined) return null;
  if (slot) return createPortal(children, slot);
  return <div className="admin-page-heading-tools is-inline">{children}</div>;
}
