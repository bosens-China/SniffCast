import { useCallback, useEffect, useRef, useState } from "react";
import type { DeviceListResponse, DlnaDevice, PendingCastState } from "@sniffcast/shared";
import { remoteApi } from "@/modules/hooks/client";
import { subscribePageWakeUp } from "@/modules/pwa/helpers";
import {
  resolveScanOutcome,
  shouldTriggerSilentScan,
  type RequireDeviceFn,
} from "./helpers";

export type { PendingCastState };

interface UseDeviceGateOptions {
  selectedDevice: DlnaDevice | null;
  devicesConnected: boolean;
  devicesLoaded: boolean;
  onDevicesUpdated: (
    devices: DlnaDevice[],
    selected: DlnaDevice | null,
    connected: boolean
  ) => void;
  showToast: (message: string, isError?: boolean) => void;
}

export function useDeviceGate({
  selectedDevice,
  devicesConnected,
  devicesLoaded,
  onDevicesUpdated,
  showToast,
}: UseDeviceGateOptions) {
  const [devicesOpen, setDevicesOpen] = useState(false);
  const [autoScanning, setAutoScanning] = useState(false);
  const [pendingCast, setPendingCast] = useState<PendingCastState | null>(null);

  const selectedRef = useRef(selectedDevice);
  const connectedRef = useRef(devicesConnected);
  const scanningRef = useRef(false);
  const lastScanAtRef = useRef(0);
  const inFlightScanRef = useRef<Promise<DeviceListResponse | null> | null>(null);
  const pendingSeqRef = useRef(0);
  const pendingRunRef = useRef<((device: DlnaDevice) => void) | null>(null);
  const initialTriggeredRef = useRef(false);

  useEffect(() => {
    selectedRef.current = selectedDevice;
    connectedRef.current = devicesConnected;
  }, [selectedDevice, devicesConnected]);

  const cancelPendingCast = useCallback(() => {
    pendingSeqRef.current += 1;
    pendingRunRef.current = null;
    setPendingCast(null);
  }, []);

  const runSilentScan = useCallback(
    async (options?: { force?: boolean }): Promise<DeviceListResponse | null> => {
      if (inFlightScanRef.current) {
        return inFlightScanRef.current;
      }
      const force = Boolean(options?.force);
      const now = Date.now();
      if (
        !force &&
        !shouldTriggerSilentScan({
          hasSelectedDevice: Boolean(selectedRef.current),
          connected: connectedRef.current,
          scanning: scanningRef.current,
          lastAttemptAt: lastScanAtRef.current,
          now,
        })
      ) {
        return null;
      }

      lastScanAtRef.current = now;
      scanningRef.current = true;
      setAutoScanning(true);

      const promise = remoteApi
        .scanDevices(undefined, { auto: true })
        .then((res) => {
          onDevicesUpdated(res.devices ?? [], res.selected ?? null, Boolean(res.connected));
          return res;
        })
        .catch(() => null)
        .finally(() => {
          scanningRef.current = false;
          inFlightScanRef.current = null;
          setAutoScanning(false);
        });

      inFlightScanRef.current = promise;
      return promise;
    },
    [onDevicesUpdated]
  );

  // First load silent scan when gateway currently has no connected TV
  useEffect(() => {
    if (!devicesLoaded || initialTriggeredRef.current) return;
    initialTriggeredRef.current = true;
    if (!selectedRef.current || !connectedRef.current) {
      void runSilentScan();
    }
  }, [devicesLoaded, runSilentScan]);

  // Silent scan when mobile PWA / browser tab wakes up with no connected TV
  useEffect(() => {
    return subscribePageWakeUp(() => {
      if (!selectedRef.current || !connectedRef.current) {
        void runSilentScan();
      }
    });
  }, [runSilentScan]);

  const requireDevice = useCallback<RequireDeviceFn>(
    (resume, label) => {
      if (selectedRef.current) {
        resume?.(selectedRef.current);
        return;
      }
      if (!resume) {
        setDevicesOpen(true);
        return;
      }

      const seq = ++pendingSeqRef.current;
      const cleanLabel = label?.trim() || "当前视频";
      pendingRunRef.current = resume;
      setPendingCast({ label: cleanLabel, phase: "scanning" });

      void (async () => {
        const res = await runSilentScan({ force: true });
        if (pendingSeqRef.current !== seq) return;

        const outcome = resolveScanOutcome(res);
        if (outcome.action === "cast") {
          let targetDevice = outcome.device;
          if (outcome.needsSelect) {
            try {
              const selected = await remoteApi.selectDevice(outcome.device.location);
              if (pendingSeqRef.current !== seq) return;
              targetDevice = selected.selected;
              onDevicesUpdated(
                res?.devices ?? [selected.selected],
                selected.selected,
                Boolean(selected.status?.connected ?? true)
              );
            } catch {
              if (pendingSeqRef.current !== seq) return;
              setPendingCast({ label: cleanLabel, phase: "selecting" });
              setDevicesOpen(true);
              showToast("连接投屏设备失败，请手动选择设备", true);
              return;
            }
          }
          const run = pendingRunRef.current;
          pendingRunRef.current = null;
          setPendingCast(null);
          run?.(targetDevice);
          return;
        }

        setPendingCast({ label: cleanLabel, phase: "selecting" });
        setDevicesOpen(true);
        showToast(
          outcome.reason === "multiple"
            ? "发现多台投屏设备，请选择一台后自动继续投屏"
            : "暂未搜到投屏设备，请确认智能电视已开机",
          outcome.reason === "empty"
        );
      })();
    },
    [onDevicesUpdated, runSilentScan, showToast]
  );

  const handleDeviceReady = useCallback((device: DlnaDevice | null) => {
    if (!device) return;
    const run = pendingRunRef.current;
    if (!run) return;
    pendingSeqRef.current += 1;
    pendingRunRef.current = null;
    setPendingCast(null);
    setDevicesOpen(false);
    run(device);
  }, []);

  const handleDevicesOpenChange = useCallback(
    (next: boolean) => {
      setDevicesOpen(next);
      if (!next) {
        cancelPendingCast();
      }
    },
    [cancelPendingCast]
  );

  return {
    devicesOpen,
    autoScanning,
    pendingCast,
    openDevices: useCallback(() => setDevicesOpen(true), []),
    handleDevicesOpenChange,
    requireDevice,
    handleDeviceReady,
    cancelPendingCast,
  };
}
