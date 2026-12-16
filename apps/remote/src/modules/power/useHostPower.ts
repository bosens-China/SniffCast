import { useCallback, useEffect, useRef, useState } from "react";
import type {
  PowerAction,
  PowerStatus,
  ScheduledPowerTask,
} from "@sniffcast/shared";
import { remoteApi } from "@/modules/hooks/client";
import {
  formatDelayLabel,
  getRemainingSeconds,
  shouldShowExecutedOfflineNotice,
} from "./helpers";

export interface ExecutedPowerNotice {
  action: PowerAction;
  label: string;
}

export function useHostPower(
  wsConnected: boolean,
  showToast: (message: string, isError?: boolean) => void
) {
  const [powerStatus, setPowerStatus] = useState<PowerStatus | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const [executedNotice, setExecutedNotice] =
    useState<ExecutedPowerNotice | null>(null);

  const lastPendingRef = useRef<ScheduledPowerTask | null>(null);
  const userCancelledRef = useRef(false);
  const prevWsConnectedRef = useRef(wsConnected);

  const applyPowerStatus = useCallback(
    (next: PowerStatus) => {
      const prevPending = lastPendingRef.current;
      lastPendingRef.current = next.pending;
      setPowerStatus(next);

      if (next.pending) {
        userCancelledRef.current = false;
        setExecutedNotice(null);
        setNowMs(Date.now());
        return;
      }

      if (next.last_error) {
        setExecutedNotice(null);
        if (prevPending) {
          showToast(next.last_error, true);
        }
        return;
      }

      if (prevPending && !userCancelledRef.current) {
        setExecutedNotice({
          action: prevPending.action,
          label: prevPending.label,
        });
      }
      userCancelledRef.current = false;
    },
    [showToast]
  );

  const refreshPowerStatus = useCallback(async () => {
    setLoading(true);
    try {
      const next = await remoteApi.getPowerStatus();
      applyPowerStatus(next);
    } catch {
      // Gateway may be offline or older version
    } finally {
      setLoading(false);
    }
  }, [applyPowerStatus]);

  useEffect(() => {
    void refreshPowerStatus();
  }, [refreshPowerStatus]);

  useEffect(() => {
    const wasConnected = prevWsConnectedRef.current;
    prevWsConnectedRef.current = wsConnected;

    if (wsConnected) {
      if (!wasConnected) {
        setExecutedNotice(null);
      }
      void refreshPowerStatus();
      return;
    }

    const pending = lastPendingRef.current;
    if (shouldShowExecutedOfflineNotice(pending, false, Date.now()) && pending) {
      lastPendingRef.current = null;
      setPowerStatus((prev) => (prev ? { ...prev, pending: null } : prev));
      setExecutedNotice({ action: pending.action, label: pending.label });
    }
  }, [wsConnected, refreshPowerStatus]);

  const pending = powerStatus?.pending ?? null;

  useEffect(() => {
    if (!pending) return;
    setNowMs(Date.now());
    const timer = window.setInterval(() => {
      setNowMs(Date.now());
    }, 1000);
    return () => window.clearInterval(timer);
  }, [pending]);

  const schedulePower = useCallback(
    async (action: PowerAction, delaySeconds: number) => {
      setBusy(true);
      try {
        const next = await remoteApi.scheduleHostPower({
          action,
          delay_seconds: delaySeconds,
        });
        applyPowerStatus(next);
        const label = next.pending?.label ?? (action === "shutdown" ? "关机" : "休眠");
        showToast(`已计划 ${formatDelayLabel(delaySeconds)}后${label}，随时可取消`);
        return true;
      } catch (err) {
        showToast(err instanceof Error ? err.message : String(err), true);
        return false;
      } finally {
        setBusy(false);
      }
    },
    [applyPowerStatus, showToast]
  );

  const cancelPower = useCallback(async () => {
    setBusy(true);
    userCancelledRef.current = true;
    try {
      const next = await remoteApi.cancelHostPower();
      applyPowerStatus(next);
      showToast("已取消电脑电源计划");
      return true;
    } catch (err) {
      userCancelledRef.current = false;
      showToast(err instanceof Error ? err.message : String(err), true);
      return false;
    } finally {
      setBusy(false);
    }
  }, [applyPowerStatus, showToast]);

  const dismissExecutedNotice = useCallback(() => {
    setExecutedNotice(null);
  }, []);

  const openDialog = useCallback(() => {
    setDialogOpen(true);
    void refreshPowerStatus();
  }, [refreshPowerStatus]);

  const remainingSeconds = getRemainingSeconds(pending, nowMs);

  return {
    powerStatus,
    pending,
    remainingSeconds,
    executedNotice,
    loading,
    busy,
    dialogOpen,
    setDialogOpen,
    openDialog,
    applyPowerStatus,
    refreshPowerStatus,
    schedulePower,
    cancelPower,
    dismissExecutedNotice,
  };
}
