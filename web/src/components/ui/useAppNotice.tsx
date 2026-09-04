"use client";

import { useCallback, useState } from "react";
import { AppDialog } from "@/components/ui/AppDialog";

type Notice =
  | {
      mode: "alert";
      title: string;
      message?: string;
      primaryLabel?: string;
      variant?: "default" | "success";
    }
  | {
      mode: "confirm";
      title: string;
      message?: string;
      primaryLabel?: string;
      secondaryLabel?: string;
      tone?: "default" | "danger";
      onConfirm: () => void | Promise<void>;
    };

/** Designed notice/confirm — replace window.alert / window.confirm. */
export function useAppNotice() {
  const [notice, setNotice] = useState<Notice | null>(null);

  const alert = useCallback((title: string, message?: string) => {
    setNotice({ mode: "alert", title, message });
  }, []);

  const success = useCallback((title: string, message?: string) => {
    setNotice({
      mode: "alert",
      title,
      message,
      variant: "success",
      primaryLabel: "Done",
    });
  }, []);

  const confirm = useCallback(
    (
      title: string,
      message: string,
      onConfirm: () => void | Promise<void>,
      opts?: { primaryLabel?: string; secondaryLabel?: string; tone?: "default" | "danger" },
    ) => {
      setNotice({
        mode: "confirm",
        title,
        message,
        onConfirm,
        primaryLabel: opts?.primaryLabel ?? "Confirm",
        secondaryLabel: opts?.secondaryLabel ?? "Cancel",
        tone: opts?.tone ?? "danger",
      });
    },
    [],
  );

  const close = useCallback(() => setNotice(null), []);

  const dialog = (
    <AppDialog
      open={!!notice}
      title={notice?.title || ""}
      message={notice?.message}
      onClose={close}
      variant={notice?.mode === "alert" ? notice.variant : "default"}
      secondaryLabel={notice?.mode === "confirm" ? notice.secondaryLabel : undefined}
      onSecondary={close}
      primaryLabel={
        notice?.mode === "confirm"
          ? notice.primaryLabel
          : notice?.primaryLabel || "OK"
      }
      tone={notice?.mode === "confirm" ? notice.tone : "default"}
      onPrimary={async () => {
        if (notice?.mode === "confirm") {
          await notice.onConfirm();
        }
        close();
      }}
    />
  );

  return { alert, success, confirm, dialog, close };
}
