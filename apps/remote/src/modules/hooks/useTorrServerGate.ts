import { useCallback, useRef, useState } from "react";
import type { TorrServerStatus } from "@sniffcast/shared";

interface UseTorrServerGateOptions {
  status: TorrServerStatus | null;
  fallbackAvailable: boolean | null;
  refreshStatus: () => Promise<void>;
  showToast: (message: string, isError?: boolean) => void;
}

export function useTorrServerGate({
  status,
  fallbackAvailable,
  refreshStatus,
  showToast,
}: UseTorrServerGateOptions) {
  const [open, setOpen] = useState(false);
  const [pendingLabel, setPendingLabel] = useState("");
  const pendingActionRef = useRef<(() => void) | null>(null);

  const ready =
    status !== null
      ? status.status === "ready" ||
        status.running ||
        (status.installed &&
          status.status !== "error" &&
          status.status !== "installing" &&
          status.status !== "starting")
      : fallbackAvailable ?? true;

  const ensureReady = useCallback(
    (label: string, onReady: () => void) => {
      if (ready) {
        onReady();
        return;
      }
      pendingActionRef.current = onReady;
      setPendingLabel(label);
      setOpen(true);
    },
    [ready]
  );

  const openManualInstall = useCallback(() => {
    pendingActionRef.current = null;
    setPendingLabel("");
    setOpen(true);
  }, []);

  const handleReady = useCallback(() => {
    setOpen(false);
    void refreshStatus();
    const pending = pendingActionRef.current;
    pendingActionRef.current = null;
    setPendingLabel("");
    showToast("TorrServer 已就绪");
    if (pending) {
      pending();
    }
  }, [refreshStatus, showToast]);

  const handleOpenChange = useCallback((next: boolean) => {
    setOpen(next);
    if (!next) {
      pendingActionRef.current = null;
      setPendingLabel("");
    }
  }, []);

  return {
    open,
    pendingLabel,
    ready,
    ensureReady,
    openManualInstall,
    handleReady,
    handleOpenChange,
  };
}
