import { useCallback, useEffect, useRef, useState } from "react";
import {
  GatewayError,
  type BrowserAuthStatus,
  type DlnaDevice,
  type HistoryItem,
  type PlaybackStatus,
  type PowerStatus,
  type SniffJobSnapshot,
  type TorrServerStatus,
} from "@sniffcast/shared";
import { remoteApi } from "./client";
import {
  isSniffJobActive,
  sendSniffSubscribe,
  shouldAcceptSniffJobUpdate,
} from "@/modules/sniff/helpers";

type WsPayload =
  | { type: "status"; data: PlaybackStatus }
  | { type: "sniff_job"; data: SniffJobSnapshot }
  | { type: "auth_browser"; data: BrowserAuthStatus }
  | { type: "torrserver_install"; data: TorrServerStatus }
  | { type: "power_state"; data: PowerStatus };

export function useRemoteGateway(
  showToast: (message: string, isError?: boolean) => void,
  onPowerState?: (status: PowerStatus) => void
) {
  const [status, setStatus] = useState<PlaybackStatus | null>(null);
  const [devices, setDevices] = useState<DlnaDevice[]>([]);
  const [selectedDevice, setSelectedDevice] = useState<DlnaDevice | null>(null);
  const [devicesConnected, setDevicesConnected] = useState(false);
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [refreshingHistory, setRefreshingHistory] = useState(false);
  const [wsConnected, setWsConnected] = useState(false);
  const [authStatus, setAuthStatus] = useState<BrowserAuthStatus | null>(null);
  const [torrserverStatus, setTorrserverStatus] =
    useState<TorrServerStatus | null>(null);
  const [activeJob, setActiveJob] = useState<SniffJobSnapshot | null>(null);
  const [submittingJob, setSubmittingJob] = useState(false);
  const [authBusy, setAuthBusy] = useState(false);

  const activeJobIdRef = useRef<string | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const onPowerStateRef = useRef(onPowerState);
  useEffect(() => { onPowerStateRef.current = onPowerState; }, [onPowerState]);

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

  const refreshAuthStatus = useCallback(async () => {
    try {
      const next = await remoteApi.getBrowserAuthStatus();
      setAuthStatus(next);
    } catch {
      // Older gateway or transient offline
    }
  }, []);

  const refreshTorrServerStatus = useCallback(async () => {
    try {
      const next = await remoteApi.getTorrServerStatus();
      setTorrserverStatus(next);
    } catch {
      // Older gateway or transient offline
    }
  }, []);

  useEffect(() => {
    void refreshStatus();
    void loadDevices();
    void loadHistory();
    void refreshAuthStatus();
    void refreshTorrServerStatus();
  }, [refreshStatus, loadDevices, loadHistory, refreshAuthStatus, refreshTorrServerStatus]);

  useEffect(() => {
    let disposed = false;
    let socket: WebSocket | null = null;
    let reconnectTimer: number | null = null;

    const connect = () => {
      if (disposed) return;
      const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
      const ws = new WebSocket(`${proto}//${window.location.host}/ws`);
      socket = ws;
      wsRef.current = ws;

      ws.onopen = () => {
        if (disposed) return;
        setWsConnected(true);
        sendSniffSubscribe(ws, activeJobIdRef.current);
      };

      ws.onmessage = (event) => {
        if (disposed) return;
        try {
          const msg = JSON.parse(String(event.data)) as Partial<WsPayload>;
          if (msg.type === "status" && msg.data) {
            applyPlaybackStatus(msg.data);
          } else if (msg.type === "sniff_job" && msg.data) {
            const incoming = msg.data;
            if (
              shouldAcceptSniffJobUpdate(
                activeJobIdRef.current,
                incoming.job_id
              )
            ) {
              setActiveJob(incoming);
            }
          } else if (msg.type === "auth_browser" && msg.data) {
            setAuthStatus(msg.data);
          } else if (msg.type === "torrserver_install" && msg.data) {
            setTorrserverStatus(msg.data);
          } else if (msg.type === "power_state" && msg.data) {
            onPowerStateRef.current?.(msg.data);
          }
        } catch {
          // Ignore malformed WS frames
        }
      };

      ws.onclose = () => {
        if (wsRef.current === ws) {
          wsRef.current = null;
        }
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
        if (wsRef.current === socket) {
          wsRef.current = null;
        }
        socket.onclose = null;
        socket.close();
      }
    };
  }, [applyPlaybackStatus]);

  useEffect(() => {
    if (!wsConnected) return;
    void loadDevices();
    void loadHistory();
    void refreshAuthStatus();
    void refreshTorrServerStatus();
  }, [wsConnected, loadDevices, loadHistory, refreshAuthStatus, refreshTorrServerStatus]);

  const resetJobOnNotFound = useCallback(
    (err: unknown, jobId: string, message: string, isError: boolean) => {
      if (
        err instanceof GatewayError &&
        err.status === 404 &&
        activeJobIdRef.current === jobId
      ) {
        activeJobIdRef.current = null;
        setActiveJob(null);
        showToast(message, isError);
        return true;
      }
      return false;
    },
    [showToast]
  );

  const activeJobId = activeJob?.job_id ?? null;
  const activeJobRunning = isSniffJobActive(activeJob?.status);

  useEffect(() => {
    if (!activeJobId || !activeJobRunning) return;

    let cancelled = false;
    const poll = async () => {
      try {
        const snap = await remoteApi.getSniffJob(activeJobId);
        if (!cancelled && shouldAcceptSniffJobUpdate(activeJobIdRef.current, snap.job_id)) {
          setActiveJob(snap);
        }
      } catch (err) {
        if (!cancelled) {
          resetJobOnNotFound(err, activeJobId, "当前解析任务已失效，请重新解析", true);
        }
      }
    };

    if (wsConnected) {
      // Single sync on WS reconnect in case a frame was missed
      void poll();
      return () => {
        cancelled = true;
      };
    }

    const interval = window.setInterval(() => {
      void poll();
    }, 1500);

    return () => {
      cancelled = true;
      window.clearInterval(interval);
    };
  }, [activeJobId, activeJobRunning, wsConnected, resetJobOnNotFound]);

  const startSniff = useCallback(
    async (rawUrl: string, forceBrowser = false) => {
      const trimmed = rawUrl.trim();
      if (!trimmed) {
        showToast("请先粘贴网页链接、YouTube 或磁力地址", true);
        return null;
      }
      setSubmittingJob(true);
      try {
        const snap = await remoteApi.createSniffJob({
          url: trimmed,
          ...(forceBrowser ? { force_browser: true } : {}),
        });
        activeJobIdRef.current = snap.job_id;
        setActiveJob(snap);
        sendSniffSubscribe(wsRef.current, snap.job_id);
        if (isSniffJobActive(snap.status)) {
          void remoteApi
            .getSniffJob(snap.job_id)
            .then((latest) => {
              if (shouldAcceptSniffJobUpdate(activeJobIdRef.current, latest.job_id)) {
                setActiveJob(latest);
              }
            })
            .catch((syncErr: unknown) => {
              resetJobOnNotFound(syncErr, snap.job_id, "当前解析任务已失效，请重新解析", true);
            });
        }
        return snap;
      } catch (err) {
        showToast(err instanceof Error ? err.message : String(err), true);
        return null;
      } finally {
        setSubmittingJob(false);
      }
    },
    [showToast, resetJobOnNotFound]
  );

  const cancelSniff = useCallback(async () => {
    const jobId = activeJobIdRef.current;
    if (!jobId) return;
    try {
      const snap = await remoteApi.cancelSniffJob(jobId);
      if (shouldAcceptSniffJobUpdate(activeJobIdRef.current, snap.job_id)) {
        setActiveJob(snap);
      }
      showToast("已停止当前解析任务");
    } catch (err) {
      if (resetJobOnNotFound(err, jobId, "解析任务已结束或失效，已重置状态", false)) {
        return;
      }
      showToast(err instanceof Error ? err.message : String(err), true);
    }
  }, [showToast, resetJobOnNotFound]);

  const clearActiveJob = useCallback(() => {
    activeJobIdRef.current = null;
    setActiveJob(null);
  }, []);

  const openAuthWindow = useCallback(
    async (url?: string) => {
      setAuthBusy(true);
      try {
        const next = await remoteApi.openBrowserAuth(url);
        setAuthStatus(next);
        showToast("已在网关电脑打开 Chrome 登录窗口");
      } catch (err) {
        showToast(err instanceof Error ? err.message : String(err), true);
      } finally {
        setAuthBusy(false);
      }
    },
    [showToast]
  );

  const completeAuth = useCallback(
    async (retryUrl?: string) => {
      setAuthBusy(true);
      try {
        const next = await remoteApi.completeBrowserAuth();
        setAuthStatus(next);
        showToast("已保存登录状态");
        if (retryUrl?.trim()) {
          await startSniff(retryUrl);
        }
      } catch (err) {
        showToast(err instanceof Error ? err.message : String(err), true);
      } finally {
        setAuthBusy(false);
      }
    },
    [showToast, startSniff]
  );

  const clearAuth = useCallback(async () => {
    setAuthBusy(true);
    try {
      const next = await remoteApi.clearBrowserAuth();
      setAuthStatus(next);
      showToast("已清除网站登录数据");
    } catch (err) {
      showToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setAuthBusy(false);
    }
  }, [showToast]);

  const updateDevicesState = useCallback(
    (nextDevices: DlnaDevice[], nextSelected: DlnaDevice | null, nextConnected: boolean) => {
      setDevices(nextDevices);
      setSelectedDevice(nextSelected);
      setDevicesConnected(nextConnected);
    },
    []
  );

  return {
    status, devices, selectedDevice, devicesConnected, history, refreshingHistory,
    wsConnected, authStatus, torrserverStatus, activeJob, submittingJob, authBusy,
    applyPlaybackStatus, refreshStatus, loadDevices, loadHistory, refreshAuthStatus,
    refreshTorrServerStatus, setTorrserverStatus, updateDevicesState,
    startSniff, cancelSniff, clearActiveJob, openAuthWindow, completeAuth, clearAuth,
  };
}
