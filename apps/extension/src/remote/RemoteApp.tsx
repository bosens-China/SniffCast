import { useCallback, useEffect, useRef, useState } from "react";
import type {
  DlnaDevice,
  HistoryItem,
  PlaybackStatus,
  ThemeMode,
} from "@sniffcast/shared";
import {
  applyTheme,
  loadSavedTheme,
  saveTheme,
  subscribeSystemTheme,
} from "@/lib/theme";
import { cn } from "@/lib/utils";
import { remoteApi } from "./client";
import { HistoryCard } from "./components/HistoryCard";
import { NowPlayingCard } from "./components/NowPlayingCard";
import { QuickCastCard } from "./components/QuickCastCard";
import { RemoteHeader } from "./components/RemoteHeader";
import { TargetDeviceCard } from "./components/TargetDeviceCard";
import { CapabilitiesDialog } from "./dialogs/CapabilitiesDialog";
import { GatewaySettingsDialog } from "./dialogs/GatewaySettingsDialog";

interface ToastState {
  id: number;
  message: string;
  isError: boolean;
}

export function RemoteApp() {
  const [themeMode, setThemeMode] = useState<ThemeMode>("system");
  const themeRef = useRef<ThemeMode>("system");

  const [status, setStatus] = useState<PlaybackStatus | null>(null);
  const [devices, setDevices] = useState<DlnaDevice[]>([]);
  const [selectedDevice, setSelectedDevice] = useState<DlnaDevice | null>(null);
  const [devicesConnected, setDevicesConnected] = useState(false);
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [refreshingHistory, setRefreshingHistory] = useState(false);
  const [wsConnected, setWsConnected] = useState(false);

  const [capsOpen, setCapsOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [toast, setToast] = useState<ToastState | null>(null);
  const toastTimerRef = useRef<number | null>(null);

  const showToast = useCallback((message: string, isError = false) => {
    if (toastTimerRef.current !== null) {
      window.clearTimeout(toastTimerRef.current);
    }
    setToast({ id: Date.now(), message, isError });
    toastTimerRef.current = window.setTimeout(() => {
      setToast(null);
      toastTimerRef.current = null;
    }, 2800);
  }, []);

  const applyPlaybackStatus = useCallback((next: PlaybackStatus) => {
    setStatus(next);
    setSelectedDevice(next.device);
    setDevicesConnected(next.connected);
  }, []);

  const refreshStatus = useCallback(async () => {
    try {
      const st = await remoteApi.getStatus();
      applyPlaybackStatus(st);
    } catch {
      // Gateway may still be starting up
    }
  }, [applyPlaybackStatus]);

  const loadDevices = useCallback(async () => {
    try {
      const data = await remoteApi.listDevices();
      setDevices(data.devices ?? []);
      setSelectedDevice(data.selected ?? null);
      setDevicesConnected(Boolean(data.connected));
    } catch (err) {
      showToast(err instanceof Error ? err.message : String(err), true);
    }
  }, [showToast]);

  const loadHistory = useCallback(async () => {
    setRefreshingHistory(true);
    try {
      const data = await remoteApi.listHistory();
      setHistory(data.items ?? []);
    } catch {
      // Non-fatal on initial load
    } finally {
      setRefreshingHistory(false);
    }
  }, []);

  useEffect(() => {
    let mounted = true;
    void loadSavedTheme().then((saved) => {
      if (!mounted) return;
      themeRef.current = saved;
      setThemeMode(saved);
      applyTheme(saved);
    });
    const unsub = subscribeSystemTheme(() => themeRef.current);
    return () => {
      mounted = false;
      unsub();
    };
  }, []);

  const handleChangeTheme = useCallback((mode: ThemeMode) => {
    themeRef.current = mode;
    setThemeMode(mode);
    void saveTheme(mode);
  }, []);

  useEffect(() => {
    void refreshStatus();
    void loadDevices();
    void loadHistory();
  }, [refreshStatus, loadDevices, loadHistory]);

  useEffect(() => {
    let disposed = false;
    let socket: WebSocket | null = null;
    let reconnectTimer: number | null = null;

    const connect = () => {
      if (disposed) return;
      const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
      const ws = new WebSocket(`${proto}//${window.location.host}/ws`);
      socket = ws;

      ws.onopen = () => {
        if (!disposed) setWsConnected(true);
      };

      ws.onmessage = (event) => {
        if (disposed) return;
        try {
          const msg = JSON.parse(String(event.data)) as {
            type?: string;
            data?: PlaybackStatus;
          };
          if (msg.type === "status" && msg.data) {
            applyPlaybackStatus(msg.data);
          }
        } catch {
          // Ignore malformed WS frames
        }
      };

      ws.onclose = () => {
        if (disposed) return;
        setWsConnected(false);
        reconnectTimer = window.setTimeout(connect, 2000);
      };

      ws.onerror = () => {
        ws.close();
      };
    };

    connect();

    return () => {
      disposed = true;
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
      }
      if (socket) {
        socket.onclose = null;
        socket.close();
      }
      if (toastTimerRef.current !== null) {
        window.clearTimeout(toastTimerRef.current);
      }
    };
  }, [applyPlaybackStatus]);

  const handleCastOrResume = useCallback(
    (nextStatus: PlaybackStatus) => {
      applyPlaybackStatus(nextStatus);
      void loadHistory();
    },
    [applyPlaybackStatus, loadHistory]
  );

  const handleDevicesUpdated = useCallback(
    (
      nextDevices: DlnaDevice[],
      nextSelected: DlnaDevice | null,
      nextConnected: boolean
    ) => {
      setDevices(nextDevices);
      setSelectedDevice(nextSelected);
      setDevicesConnected(nextConnected);
    },
    []
  );

  const baseUrl = status?.base_url || window.location.origin;

  return (
    <div className="min-h-dvh bg-background text-foreground">
      <div className="mx-auto flex w-full max-w-4xl flex-col gap-4 px-3.5 py-4 sm:px-6 sm:py-6">
        <RemoteHeader
          baseUrl={baseUrl}
          wsConnected={wsConnected}
          themeMode={themeMode}
          onChangeTheme={handleChangeTheme}
          onOpenCapabilities={() => setCapsOpen(true)}
          onOpenSettings={() => setSettingsOpen(true)}
        />

        <main className="grid grid-cols-1 items-start gap-4 lg:grid-cols-12">
          <div className="flex flex-col gap-4 lg:col-span-7">
            <TargetDeviceCard
              devices={devices}
              selectedDevice={selectedDevice}
              connected={devicesConnected}
              onDevicesUpdated={handleDevicesUpdated}
              onStatusUpdated={applyPlaybackStatus}
              onToast={showToast}
            />

            <NowPlayingCard
              status={status}
              onStatusUpdated={applyPlaybackStatus}
              onToast={showToast}
            />
          </div>

          <div className="flex flex-col gap-4 lg:col-span-5">
            <QuickCastCard
              onCastSuccess={handleCastOrResume}
              onToast={showToast}
            />

            <HistoryCard
              items={history}
              refreshing={refreshingHistory}
              onRefresh={() => void loadHistory()}
              onResumed={handleCastOrResume}
              onToast={showToast}
            />
          </div>
        </main>
      </div>

      <CapabilitiesDialog open={capsOpen} onOpenChange={setCapsOpen} />

      <GatewaySettingsDialog
        open={settingsOpen}
        onOpenChange={setSettingsOpen}
        onSaved={() => void refreshStatus()}
        onToast={showToast}
      />

      {toast && (
        <div
          key={toast.id}
          role="status"
          aria-live="polite"
          className="pointer-events-none fixed inset-x-0 bottom-5 z-50 flex justify-center px-4"
        >
          <div
            className={cn(
              "max-w-md rounded-full border px-4 py-2 text-center text-xs font-medium shadow-lg backdrop-blur-xs",
              toast.isError
                ? "border-destructive/40 bg-card text-destructive"
                : "border-border bg-card text-foreground"
            )}
          >
            {toast.message}
          </div>
        </div>
      )}
    </div>
  );
}
