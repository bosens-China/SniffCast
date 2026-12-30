import { useCallback, useEffect, useRef, useState } from "react";
import type {
  BrowserAuthStatus,
  DeviceListResponse,
  DlnaDevice,
  HistoryItem,
  PlaybackStatus,
  PowerStatus,
  SniffJobSnapshot,
  TorrServerStatus,
} from "@sniffcast/shared";
import { remoteApi } from "./client";
import {
  getWsReconnectDelayMs,
  isSniffJobActive,
  isSniffJobNotFoundError,
  sendSniffSubscribe,
  shouldAcceptSniffJobUpdate,
  shouldScheduleWsReconnect,
} from "@/modules/sniff/helpers";
import { subscribePageWakeUp } from "@/modules/pwa/helpers";

type WsPayload =
  | { type: "status"; data: PlaybackStatus }
  | { type: "devices"; data: DeviceListResponse }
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
  const [devicesLoaded, setDevicesLoaded] = useState(false);
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [refreshingHistory, setRefreshingHistory] = useState(false);
  const [wsConnected, setWsConnected] = useState(false);
  const [authStatus, setAuthStatus] = useState<BrowserAuthStatus | null>(null);
  const [torrserverStatus, setTorrserverStatus] = useState<TorrServerStatus | null>(null);
  const [activeJob, setActiveJob] = useState<SniffJobSnapshot | null>(null);
  const [submittingJob, setSubmittingJob] = useState(false);
  const [authBusy, setAuthBusy] = useState(false);

  const activeJobIdRef = useRef<string | null>(null);
  const sniffSeqRef = useRef(0);
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectNowRef = useRef<() => void>(() => {});
  const onPowerStateRef = useRef(onPowerState);
  useEffect(() => { onPowerStateRef.current = onPowerState; }, [onPowerState]);
  const reconnectNow = useCallback(() => reconnectNowRef.current(), []);

  const applyPlaybackStatus = useCallback((next: PlaybackStatus) => {
    setStatus(next);
    setSelectedDevice(next.device);
    setDevicesConnected(next.connected);
  }, []);

  const refreshStatus = useCallback(async () => {
    try { applyPlaybackStatus(await remoteApi.getStatus()); } catch {}
  }, [applyPlaybackStatus]);

  const loadDevices = useCallback(async () => {
    try {
      const data = await remoteApi.listDevices();
      setDevices(data.devices ?? []);
      setSelectedDevice(data.selected ?? null);
      setDevicesConnected(Boolean(data.connected));
    } catch (err) {
      showToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setDevicesLoaded(true);
    }
  }, [showToast]);

  const loadHistory = useCallback(async () => {
    setRefreshingHistory(true);
    try {
      const data = await remoteApi.listHistory();
      setHistory(data.items ?? []);
    } catch {} finally {
      setRefreshingHistory(false);
    }
  }, []);

  const refreshAuthStatus = useCallback(async () => {
    try { setAuthStatus(await remoteApi.getBrowserAuthStatus()); } catch {}
  }, []);

  const refreshTorrServerStatus = useCallback(async () => {
    try { setTorrserverStatus(await remoteApi.getTorrServerStatus()); } catch {}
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
    let pongTimer: number | null = null;
    let reconnectAttempt = 0;

    const clearTimer = (id: number | null) => {
      if (id !== null) window.clearTimeout(id);
      return null;
    };

    const teardownSocket = () => {
      if (!socket) return;
      if (wsRef.current === socket) wsRef.current = null;
      socket.onopen = socket.onmessage = socket.onerror = socket.onclose = null;
      socket.close();
      socket = null;
    };

    const connect = () => {
      if (disposed) return;
      reconnectTimer = clearTimer(reconnectTimer);
      pongTimer = clearTimer(pongTimer);
      const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
      const ws = new WebSocket(`${proto}//${window.location.host}/ws`);
      socket = ws;
      wsRef.current = ws;

      ws.onopen = () => {
        if (disposed) return;
        reconnectAttempt = 0;
        setWsConnected(true);
        sendSniffSubscribe(ws, activeJobIdRef.current);
      };

      ws.onmessage = (event) => {
        if (disposed) return;
        pongTimer = clearTimer(pongTimer);
        try {
          const msg = JSON.parse(String(event.data)) as Partial<WsPayload>;
          if (msg.type === "status" && msg.data) {
            applyPlaybackStatus(msg.data);
          } else if (msg.type === "devices" && msg.data) {
            setDevices(msg.data.devices ?? []);
            setSelectedDevice(msg.data.selected ?? null);
            setDevicesConnected(Boolean(msg.data.connected));
            setDevicesLoaded(true);
          } else if (msg.type === "sniff_job" && msg.data) {
            if (shouldAcceptSniffJobUpdate(activeJobIdRef.current, msg.data.job_id)) {
              setActiveJob(msg.data);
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
        if (wsRef.current === ws) wsRef.current = null;
        if (socket === ws) socket = null;
        pongTimer = clearTimer(pongTimer);
        if (disposed) return;
        setWsConnected(false);
        reconnectTimer = clearTimer(reconnectTimer);
        if (!shouldScheduleWsReconnect(document.visibilityState)) return;
        const delay = getWsReconnectDelayMs(reconnectAttempt);
        reconnectAttempt += 1;
        reconnectTimer = window.setTimeout(connect, delay);
      };

      ws.onerror = () => { ws.close(); };
    };

    const forceReconnect = () => {
      if (disposed) return;
      reconnectAttempt = 0;
      reconnectTimer = clearTimer(reconnectTimer);
      pongTimer = clearTimer(pongTimer);
      teardownSocket();
      setWsConnected(false);
      connect();
    };

    reconnectNowRef.current = () => {
      forceReconnect();
      void refreshStatus();
    };

    connect();
    const unsubscribeWakeUp = subscribePageWakeUp(() => {
      if (disposed) return;
      void refreshStatus();
      if (socket && socket.readyState === WebSocket.OPEN) {
        try {
          pongTimer = clearTimer(pongTimer);
          socket.send("ping");
          pongTimer = window.setTimeout(forceReconnect, 4000);
          return;
        } catch {
          // Fall through to reconnect stale socket
        }
      }
      if (!socket || socket.readyState !== WebSocket.CONNECTING) forceReconnect();
    });

    return () => {
      disposed = true;
      reconnectNowRef.current = () => {};
      unsubscribeWakeUp();
      reconnectTimer = clearTimer(reconnectTimer);
      pongTimer = clearTimer(pongTimer);
      teardownSocket();
    };
  }, [applyPlaybackStatus, refreshStatus]);

  useEffect(() => {
    if (!wsConnected) return;
    void loadDevices();
    void loadHistory();
    void refreshAuthStatus();
    void refreshTorrServerStatus();
  }, [wsConnected, loadDevices, loadHistory, refreshAuthStatus, refreshTorrServerStatus]);

  const resetJobOnNotFound = useCallback(
    (err: unknown, jobId: string, message: string, isError: boolean) => {
      if (isSniffJobNotFoundError(err) && activeJobIdRef.current === jobId) {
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
      void poll();
      return () => { cancelled = true; };
    }
    const interval = window.setInterval(() => { void poll(); }, 1500);
    return () => { cancelled = true; window.clearInterval(interval); };
  }, [activeJobId, activeJobRunning, wsConnected, resetJobOnNotFound]);

  const startSniff = useCallback(
    async (rawUrl: string, forceBrowser = false) => {
      const trimmed = rawUrl.trim();
      if (!trimmed) {
        showToast("请先粘贴网页链接、YouTube 或磁力地址", true);
        return null;
      }
      const seq = ++sniffSeqRef.current;
      activeJobIdRef.current = null;
      setActiveJob(null);
      setSubmittingJob(true);
      try {
        const snap = await remoteApi.createSniffJob({
          url: trimmed,
          ...(forceBrowser ? { force_browser: true } : {}),
        });
        if (sniffSeqRef.current !== seq) return null;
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
        if (sniffSeqRef.current === seq) {
          showToast(err instanceof Error ? err.message : String(err), true);
        }
        return null;
      } finally {
        if (sniffSeqRef.current === seq) setSubmittingJob(false);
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
    sniffSeqRef.current += 1;
    activeJobIdRef.current = null;
    setActiveJob(null);
    setSubmittingJob(false);
  }, []);

  const runAuthAction = useCallback(
    async (task: () => Promise<BrowserAuthStatus>, successToast: string) => {
      setAuthBusy(true);
      try {
        setAuthStatus(await task());
        showToast(successToast);
        return true;
      } catch (err) {
        showToast(err instanceof Error ? err.message : String(err), true);
        return false;
      } finally {
        setAuthBusy(false);
      }
    },
    [showToast]
  );

  const openAuthWindow = useCallback(
    async (url?: string) => {
      await runAuthAction(() => remoteApi.openBrowserAuth(url), "已在网关电脑打开 Chrome 登录窗口");
    },
    [runAuthAction]
  );

  const completeAuth = useCallback(
    async (retryUrl?: string) => {
      if ((await runAuthAction(() => remoteApi.completeBrowserAuth(), "已保存登录状态")) && retryUrl?.trim()) {
        await startSniff(retryUrl);
      }
    },
    [runAuthAction, startSniff]
  );

  const clearAuth = useCallback(async () => {
    await runAuthAction(() => remoteApi.clearBrowserAuth(), "已清除网站登录数据");
  }, [runAuthAction]);

  const updateDevicesState = useCallback(
    (nextDevices: DlnaDevice[], nextSelected: DlnaDevice | null, nextConnected: boolean) => {
      setDevices(nextDevices);
      setSelectedDevice(nextSelected);
      setDevicesConnected(nextConnected);
    },
    []
  );

  return {
    status, devices, selectedDevice, devicesConnected, devicesLoaded, history, refreshingHistory,
    wsConnected, authStatus, torrserverStatus, activeJob, submittingJob, authBusy,
    applyPlaybackStatus, refreshStatus, reconnectNow, loadDevices, loadHistory, refreshAuthStatus,
    refreshTorrServerStatus, setTorrserverStatus, updateDevicesState,
    startSniff, cancelSniff, clearActiveJob, openAuthWindow, completeAuth, clearAuth,
  };
}
