import { useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Film,
  Info,
  Loader2,
  Magnet,
} from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@sniffcast/ui/tabs";
import { HeaderBar } from "@/components/layout/HeaderBar";
import { TvSetupGate } from "@/components/layout/TvSetupGate";
import { MagnetCastTab } from "@/components/magnet/MagnetCastTab";
import { SettingsDialog } from "@/components/settings/SettingsDialog";
import { SniffListTab } from "@/components/sniff/SniffListTab";
import { YouTubeCastCard } from "@/components/youtube/YouTubeCastCard";
import { hasExtensionRuntime, subscribeSniffUpdates } from "@/lib/runtime/bridge";
import { onMessage } from "@/lib/runtime/messaging";
import { subscribeSystemTheme } from "@sniffcast/ui/theme";
import { cn } from "@sniffcast/ui/utils";
import { useAppStore, type MainTab } from "@/store/useAppStore";

interface AppProps {
  surface: "popup" | "sidepanel";
}

export function App({ surface }: AppProps) {
  const init = useAppStore((s) => s.init);
  const setSurface = useAppStore((s) => s.setSurface);
  const pollStatus = useAppStore((s) => s.pollStatus);
  const refreshTabSnapshot = useAppStore((s) => s.refreshTabSnapshot);
  const handleCastJobUpdated = useAppStore((s) => s.handleCastJobUpdated);
  const handleCastSessionsUpdated = useAppStore(
    (s) => s.handleCastSessionsUpdated
  );
  const activeTab = useAppStore((s) => s.activeTab);
  const setActiveTab = useAppStore((s) => s.setActiveTab);
  const tabSnapshot = useAppStore((s) => s.tabSnapshot);
  const settingsOpen = useAppStore((s) => s.settingsOpen);
  const toast = useAppStore((s) => s.toast);

  const [tvPanelOpen, setTvPanelOpen] = useState(false);
  const [showAllOnYouTube, setShowAllOnYouTube] = useState(false);

  useEffect(() => {
    setSurface(surface);
  }, [surface, setSurface]);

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

    const cleanups: Array<() => void> = [];
    if (hasExtensionRuntime()) {
      chrome.tabs?.onActivated?.addListener(handleTabActivated);
      chrome.tabs?.onUpdated?.addListener(handleTabUpdated);
      cleanups.push(
        () => chrome.tabs?.onActivated?.removeListener(handleTabActivated),
        () => chrome.tabs?.onUpdated?.removeListener(handleTabUpdated),
        onMessage("CAST_JOB_UPDATED", ({ data }) => handleCastJobUpdated(data)),
        onMessage("CAST_SESSIONS_UPDATED", ({ data }) =>
          handleCastSessionsUpdated(data)
        ),
        onMessage("PAGE_URL_CHANGED", () => scheduleSnapshotRefresh()),
        subscribeSniffUpdates(
          () => useAppStore.getState().tabSnapshot?.tabId,
          scheduleSnapshotRefresh
        )
      );
    }

    return () => {
      unsubTheme();
      clearInterval(statusTimer);
      if (snapRefreshTimer !== null) {
        clearTimeout(snapRefreshTimer);
      }
      for (const cleanup of cleanups) cleanup();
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
          ? cn(
              "relative flex w-[400px] max-h-[600px] flex-col overflow-hidden bg-background text-foreground",
              settingsOpen && "min-h-[540px]"
            )
          : "relative flex h-screen w-full flex-col overflow-hidden bg-background text-foreground"
      }
    >
      <HeaderBar
        surface={surface}
        tvPanelOpen={tvPanelOpen}
        onToggleTvPanel={() => setTvPanelOpen((v) => !v)}
      />

      <main className="min-h-0 flex-1 overflow-y-auto px-3 py-2 space-y-2">
        <TvSetupGate
          expanded={tvPanelOpen}
          onClose={() => setTvPanelOpen(false)}
        />

        {isDedicatedYouTubeMode && tabSnapshot?.youtube ? (
          <div className="space-y-1.5">
            <YouTubeCastCard youtube={tabSnapshot.youtube} dedicated />
            <div className="flex justify-center">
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
              <YouTubeCastCard
                youtube={tabSnapshot.youtube}
                onReturnDedicated={() => setShowAllOnYouTube(false)}
              />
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
                    <Badge variant="default" className="px-1.5 py-0 text-[10px]">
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
        <div className="pointer-events-none fixed top-14 left-1/2 z-50 flex w-full -translate-x-1/2 justify-center px-3">
          <div
            className={cn(
              "inline-flex max-w-[92%] items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-medium shadow-lg backdrop-blur-md",
              toast.tone === "error"
                ? "border-destructive/45 bg-destructive/95 text-destructive-foreground"
                : "border-border bg-card/95 text-foreground"
            )}
          >
            {toast.tone === "loading" ? (
              <Loader2 className="size-3.5 shrink-0 animate-spin text-foreground" />
            ) : toast.tone === "success" ? (
              <CheckCircle2 className="size-3.5 shrink-0 text-emerald-500" />
            ) : toast.tone === "error" ? (
              <AlertCircle className="size-3.5 shrink-0" />
            ) : (
              <Info className="size-3.5 shrink-0 text-muted-foreground" />
            )}
            <span className="truncate">{toast.text}</span>
          </div>
        </div>
      )}
    </div>
  );
}
