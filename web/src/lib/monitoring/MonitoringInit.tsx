"use client";

import { useEffect } from "react";

import { startMonitoring } from "./index";

/** Mounted once by the root layout, and only when monitoring is enabled at build time. */
export function MonitoringInit() {
  useEffect(() => {
    startMonitoring();
  }, []);
  return null;
}
