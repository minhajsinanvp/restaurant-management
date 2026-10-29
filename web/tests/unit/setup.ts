// Global test setup: in-memory IndexedDB for Dexie (POS offline outbox).
import "fake-indexeddb/auto";
import { beforeEach } from "vitest";

import { forgetRememberedGets } from "@/lib/admin/rememberedGets";

// Admin's remembered lists live in module memory: start every test without the last test's.
beforeEach(() => forgetRememberedGets());
