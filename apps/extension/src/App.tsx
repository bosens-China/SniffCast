import { useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Film,
  Info,
  Loader2,
  Magnet,
} from "lucide-react";
import type {
  ActiveCastJob,
  PlaybackStatus,
  TabCastSessionInfo,
} from "@sniffcast/shared";
import { Badge } from "@/components/ui/badge";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { HeaderBar } from "@/components/HeaderBar";
import { MagnetCastTab } from "@/components/MagnetCastTab";
import { SettingsDialog } from "@/components/SettingsDialog";
import { SniffListTab } from "@/components/SniffListTab";
import { TvSetupGate } from "@/components/TvSetupGate";
import { YouTubeCastCard } from "@/components/YouTubeCastCard";
import { subscribeSystemTheme } from "@/lib/theme";
import { useAppStore, type MainTab } from "@/store/useAppStore";

interface AppProps {
  surface: "popup" | "sidepanel";
}

export function App({ surface }: AppProps) {
  const init = useAppStore((s) => s.init);
  const setSurface = useAppStore((s) => s.setSurface);
  const setOnCastSuccess = useAppStore((s) => s.setOnCastSuccess);
  const pollStatus = useAppStore((s) => s.pollStatus);
  const refreshTabSnapshot = useAppStore((s) => s.refreshTabSnapshot);
  const handleCastJobUpdated = useAppStore((s) => s.handleCastJobUpdated);
  const handleCastSessionsUpdated = useAppStore(
    (s) => s.handleCastSessionsUpdated
  );
  const activeTab = useAppStore((s) => s.activeTab);
  const setActiveTab = useAppStore((s) => s.setActiveTab);
  const tabSnapshot = useAppStore((s) => s.tabSnapshot);
  const toast = useAppStore((s) => s.toast);

  const [tvPanelOpen, setTvPanelOpen] = useState(false);
  const [showAllOnYouTube, setShowAllOnYouTube] = useState(false);

  useEffect(() => {
    setSurface(surface);
    // Keep popup open after casting so user sees toast & status clearly
    setOnCastSuccess(null);
    return () => {
      setOnCastSuccess(null);
    };
  }, [surface, setSurface, setOnCastSuccess]);

  useEffect(() => {
    void init();
    const unsubTheme = subscribeSystemTheme(() => useAppStore.getState().theme);

    const statusTimer = setInterval(() => {
      void pollStatus();
    }, 2000);

    let snapRefreshTimer: ReturnType<typeof setTimeout> | null = null;
    const scheduleSnapshotRefresh = () => {
      if (snapRefreshTimer !== null) {
        clearTimeout(snapRefreshTimer);
      }
      snapRefreshTimer = setTimeout(() => {
        snapRefreshTimer = null;
        void refreshTabSnapshot();
      }, 200);
    };

    const handleTabActivated = () => {
      scheduleSnapshotRefresh();
    };

    const handleTabUpdated = (
      tabId: number,
      changeInfo: { url?: string; status?: string },
      tab: { active?: boolean }
    ) => {
      if (!changeInfo.url && changeInfo.status !== "complete") return;
      const currentTabId = useAppStore.getState().tabSnapshot?.tabId;
      if (tab.active || (currentTabId != null && tabId === currentTabId)) {
        scheduleSnapshotRefresh();
      }
    };

    const handleRuntimeMessage = (message: unknown) => {
      if (!message || typeof message !== "object") return;
      const msg = message as Record<string, unknown>;
      if (msg.type === "CAST_JOB_UPDATED") {
        handleCastJobUpdated({
          job: (msg.job as ActiveCastJob | null | undefined) ?? null,
          status: (msg.status as PlaybackStatus | null | undefined) ?? null,
          completedTitle:
            typeof msg.completedTitle === "string"
              ? msg.completedTitle
              : undefined,
          tabId: typeof msg.tabId === "number" ? msg.tabId : undefined,
        });
        return;
      }
      if (msg.type === "CAST_SESSIONS_UPDATED" && Array.isArray(msg.sessions)) {
        handleCastSessionsUpdated(msg.sessions as TabCastSessionInfo[]);
        return;
      }
      if (msg.type === "PAGE_URL_CHANGED") {
        scheduleSnapshotRefresh();
      }
    };

    const handleSessionStorageChanged = (
      changes: Record<string, chrome.storage.StorageChange>
    ) => {
      const currentTabId = useAppStore.getState().tabSnapshot?.tabId;
      const keys = Object.keys(changes);
      const hasSniffUpdate = keys.some((k) => {
        if (!k.startsWith("sniff_tab_")) return false;
        if (currentTabId == null) return true;
        return k === `sniff_tab_${currentTabId}`;
      });
      if (hasSniffUpdate) {
        scheduleSnapshotRefresh();
      }
    };

    if (typeof chrome !== "undefined") {
      chrome.tabs?.onActivated?.addListener(handleTabActivated);
      chrome.tabs?.onUpdated?.addListener(handleTabUpdated);
      chrome.runtime?.onMessage?.addListener(handleRuntimeMessage);
      chrome.storage?.session?.onChanged?.addListener(
        handleSessionStorageChanged
      );
    }

    return () => {
      unsubTheme();
      clearInterval(statusTimer);
      if (snapRefreshTimer !== null) {
        clearTimeout(snapRefreshTimer);
      }
      if (typeof chrome !== "undefined") {
        chrome.tabs?.onActivated?.removeListener(handleTabActivated);
        chrome.tabs?.onUpdated?.removeListener(handleTabUpdated);
        chrome.runtime?.onMessage?.removeListener(handleRuntimeMessage);
        chrome.storage?.session?.onChanged?.removeListener(
          handleSessionStorageChanged
        );
      }
    };
  }, [
    init,
    pollStatus,
    refreshTabSnapshot,
    handleCastJobUpdated,
    handleCastSessionsUpdated,
  ]);

  const sniffCount = tabSnapshot?.media?.length || 0;
  const magnetCount = tabSnapshot?.magnets?.length || 0;
  const isDedicatedYouTubeMode =
    Boolean(tabSnapshot?.youtube) && !showAllOnYouTube;

  return (
    <div
      className={
        surface === "popup"
          ? "relative flex h-[520px] w-[400px] flex-col overflow-hidden bg-background text-foreground"
          : "relative flex h-screen w-full flex-col overflow-hidden bg-background text-foreground"
      }
    >
      <HeaderBar
        surface={surface}
        tvPanelOpen={tvPanelOpen}
        onToggleTvPanel={() => setTvPanelOpen((v) => !v)}
      />

      <main className="flex-1 overflow-y-auto px-3 py-2.5 space-y-2.5">
        <TvSetupGate
          expanded={tvPanelOpen}
          onClose={() => setTvPanelOpen(false)}
        />

        {isDedicatedYouTubeMode && tabSnapshot?.youtube ? (
          <div className="space-y-2.5">
            <YouTubeCastCard youtube={tabSnapshot.youtube} dedicated />
            <div className="flex justify-center pt-0.5">
              <button
                type="button"
                onClick={() => setShowAllOnYouTube(true)}
                className="text-[11px] text-muted-foreground hover:text-foreground underline-offset-2 hover:underline cursor-pointer"
              >
                需要手动粘贴磁力或其他链接？切换到全部模式
              </button>
            </div>
          </div>
        ) : (
          <>
            {tabSnapshot?.youtube && (
              <div className="space-y-1.5">
                <YouTubeCastCard youtube={tabSnapshot.youtube} />
                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={() => setShowAllOnYouTube(false)}
                    className="text-[11px] text-primary hover:underline cursor-pointer"
                  >
                    返回 YouTube 专属模式
                  </button>
                </div>
              </div>
            )}

            <Tabs
              value={activeTab}
              onValueChange={(v) => setActiveTab(v as MainTab)}
            >
              <TabsList>
                <TabsTrigger value="sniff">
                  <Film className="size-3.5" />
                  <span>视频嗅探</span>
                  {sniffCount > 0 && (
                    <Badge variant="default" className="px-1.5 py-0 text-[10px]">
                      {sniffCount}
                    </Badge>
                  )}
                </TabsTrigger>

                <TabsTrigger value="magnet">
                  <Magnet className="size-3.5" />
                  <span>磁力 / 链接</span>
                  {magnetCount > 0 && (
                    <Badge variant="warning" className="px-1.5 py-0 text-[10px]">
                      {magnetCount}
                    </Badge>
                  )}
                </TabsTrigger>
              </TabsList>

              <TabsContent value="sniff">
                <SniffListTab />
              </TabsContent>

              <TabsContent value="magnet">
                <MagnetCastTab />
              </TabsContent>
            </Tabs>
          </>
        )}
      </main>

      <SettingsDialog />

      {toast && (
        <div className="pointer-events-none fixed top-14 left-1/2 z-50 -translate-x-1/2 px-3 w-full flex justify-center">
          <div
            className={`inline-flex max-w-[92%] items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-medium shadow-lg backdrop-blur-md ${
              toast.tone === "error"
                ? "border-destructive/45 bg-destructive/95 text-destructive-foreground"
                : toast.tone === "success"
                  ? "border-emerald-500/45 bg-emerald-600/95 text-white"
                  : toast.tone === "loading"
                    ? "border-primary/40 bg-card/95 text-foreground"
                    : "border-border bg-card/95 text-foreground"
            }`}
          >
            {toast.tone === "loading" ? (
              <Loader2 className="size-3.5 shrink-0 animate-spin text-primary" />
            ) : toast.tone === "success" ? (
              <CheckCircle2 className="size-3.5 shrink-0" />
            ) : toast.tone === "error" ? (
              <AlertCircle className="size-3.5 shrink-0" />
            ) : (
              <Info className="size-3.5 shrink-0 text-primary" />
            )}
            <span className="truncate">{toast.text}</span>
          </div>
        </div>
      )}
    </div>
  );
}
