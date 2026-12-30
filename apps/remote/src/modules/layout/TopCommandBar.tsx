import { type RefObject, useState } from "react";
import { flushSync } from "react-dom";
import type {
  BrowserAuthStatus,
  CatalogSearchHistoryItem,
  DlnaDevice,
  PlaybackStatus,
  ThemeMode,
} from "@sniffcast/shared";
import { cn } from "@sniffcast/ui/utils";
import { classifySmartInput, normalizeDirectInput } from "@/modules/catalog/helpers";
import type { RequireDeviceFn } from "@/modules/devices/helpers";
import { LocalCastDialog } from "@/modules/local/LocalCastDialog";
import { canReadClipboard, readClipboardText, triggerHaptic } from "@/modules/pwa/helpers";
import type { PwaLifecycleState } from "@/modules/pwa/usePwaLifecycle";
import type { ScreenWakeLockState } from "@/modules/pwa/useScreenWakeLock";
import { SearchHistoryPopover } from "@/modules/search/SearchHistoryPopover";
import { useViewport } from "@/modules/viewport/useViewport";
import { SearchCommandRow } from "./topbar/SearchCommandRow";
import { TouchHeaderRow } from "./topbar/TouchHeaderRow";
import type { RemoteSection } from "./types";

interface TopCommandBarProps {
  onCastSuccess: (status: PlaybackStatus, expand?: boolean) => void;
  activeSection: RemoteSection;
  routeName?: "home" | "search" | "detail" | "youtube" | "sniff" | "history";
  onSelectSection: (section: RemoteSection) => void;
  wsConnected: boolean;
  historyCount: number;
  submitting: boolean;
  searching: boolean;
  selectedDevice: DlnaDevice | null;
  devicesConnected: boolean;
  scanningDevices?: boolean;
  authStatus: BrowserAuthStatus | null;
  themeMode: ThemeMode;
  onChangeTheme: (mode: ThemeMode) => void;
  onOpenDeviceDrawer: () => void;
  onRequireDevice: RequireDeviceFn;
  onOpenSettings: () => void;
  onOpenPower: () => void;
  powerPending: boolean;
  showFocusRemote: boolean;
  onOpenFocusMode: () => void;
  pwa: PwaLifecycleState;
  wakeLock: ScreenWakeLockState;
  syncedQuery?: string;
  searchHistory?: CatalogSearchHistoryItem[];
  onRemoveSearchHistory?: (query: string) => void;
  onClearSearchHistory?: () => void;
  onSearchCatalog: (query: string) => void;
  onStartSniff: (url: string) => Promise<unknown>;
  onToast: (message: string, isError?: boolean) => void;
  inputRef?: RefObject<HTMLInputElement | null>;
  mobileSearchOpen?: boolean;
  onMobileSearchOpenChange?: (open: boolean) => void;
}

export function TopCommandBar(props: TopCommandBarProps) {
  const {
    activeSection, routeName = "home", onSelectSection, wsConnected, historyCount,
    submitting, searching, selectedDevice, devicesConnected, scanningDevices, authStatus,
    themeMode, onChangeTheme, onOpenDeviceDrawer, onRequireDevice, onOpenSettings, onOpenPower,
    powerPending, showFocusRemote, onOpenFocusMode, pwa, wakeLock, syncedQuery = "",
    searchHistory = [], onRemoveSearchHistory, onClearSearchHistory,
    onSearchCatalog, onStartSniff, onToast, onCastSuccess, inputRef,
    mobileSearchOpen: controlledMobileSearchOpen,
    onMobileSearchOpenChange,
  } = props;
  const { isMobile, isTablet, isTouch, isDesktop } = useViewport();
  const [queryOrUrl, setQueryOrUrl] = useState(syncedQuery);
  const [prevSyncedQuery, setPrevSyncedQuery] = useState(syncedQuery);
  const [internalMobileSearchOpen, setInternalMobileSearchOpen] = useState(false);
  const [prevRouteName, setPrevRouteName] = useState(routeName);
  const [pasting, setPasting] = useState(false);
  const [mobileHistoryOpen, setMobileHistoryOpen] = useState(false);

  const mobileSearchOpen = controlledMobileSearchOpen ?? internalMobileSearchOpen;
  const setMobileSearchOpen = (next: boolean) => {
    if (onMobileSearchOpenChange) onMobileSearchOpenChange(next);
    else setInternalMobileSearchOpen(next);
  };

  if (syncedQuery !== prevSyncedQuery) {
    setPrevSyncedQuery(syncedQuery);
    setQueryOrUrl(syncedQuery);
  }
  if (routeName !== prevRouteName) {
    setPrevRouteName(routeName);
    if (!onMobileSearchOpenChange) setInternalMobileSearchOpen(false);
  }

  const showTouchHeader = isTouch && !(isMobile && mobileSearchOpen);
  const showSearchRow = !isMobile || mobileSearchOpen;
  const showMobileLocalRow = isMobile && mobileSearchOpen;
  const intent = classifySmartInput(queryOrUrl);
  const submitBusy = intent === "url" ? submitting : searching;
  const clipboardSupported = canReadClipboard();

  const submitValue = async (rawValue: string) => {
    const nextIntent = classifySmartInput(rawValue);
    if (nextIntent === "empty") return;
    if (nextIntent === "url") {
      if (submitting) return;
      if (isMobile && mobileSearchOpen) setMobileSearchOpen(false);
      await onStartSniff(normalizeDirectInput(rawValue));
      return;
    }
    if (searching) return;
    if (isMobile && mobileSearchOpen) setMobileSearchOpen(false);
    onSearchCatalog(rawValue.trim());
  };

  const handleSubmit = async () => {
    if (intent === "empty" || submitBusy) return;
    await submitValue(queryOrUrl);
  };

  const handlePaste = async () => {
    if (pasting) return;
    setPasting(true);
    try {
      const text = (await readClipboardText()).trim();
      if (!text) {
        onToast("剪贴板为空或未授权读取，请长按输入框手动粘贴", true);
        return;
      }
      setQueryOrUrl(text);
      await submitValue(text);
    } finally {
      setPasting(false);
    }
  };

  const handleToggleMobileSearch = () => {
    triggerHaptic(6);
    const next = !mobileSearchOpen;
    if (!next) {
      setMobileHistoryOpen(false);
      setMobileSearchOpen(false);
      return;
    }
    flushSync(() => setMobileSearchOpen(true));
    const input = inputRef?.current;
    if (input) {
      input.focus({ preventScroll: true });
      if (input.value) input.select();
    }
  };

  const actionLabel =
    intent === "url"
      ? submitting ? "提交中..." : "解析投屏"
      : searching ? "搜索中..." : "搜索";

  return (
    <header className="sticky top-0 z-30 border-b border-border/80 bg-background/90 pt-[env(safe-area-inset-top)] backdrop-blur-md">
      <div className="mx-auto flex w-full max-w-[1440px] flex-col gap-2 px-3 py-2 sm:px-5 sm:py-2.5 lg:px-6 lg:py-3">
        {showTouchHeader ? (
          <TouchHeaderRow
            isMobile={isMobile}
            isTablet={isTablet}
            activeSection={activeSection}
            onSelectSection={onSelectSection}
            wsConnected={wsConnected}
            historyCount={historyCount}
            selectedDevice={selectedDevice}
            devicesConnected={devicesConnected}
            scanningDevices={scanningDevices}
            authStatus={authStatus}
            themeMode={themeMode}
            onChangeTheme={onChangeTheme}
            onOpenDeviceDrawer={onOpenDeviceDrawer}
            onOpenSettings={onOpenSettings}
            onOpenPower={onOpenPower}
            powerPending={powerPending}
            mobileSearchOpen={mobileSearchOpen}
            onToggleMobileSearch={handleToggleMobileSearch}
            showFocusRemote={showFocusRemote}
            onOpenFocusMode={onOpenFocusMode}
            pwa={pwa}
            wakeLock={wakeLock}
            onToast={onToast}
          />
        ) : null}

        <div
          className={cn(
            "gap-2",
            showSearchRow
              ? isMobile
                ? "flex flex-col items-stretch"
                : "flex flex-row items-center"
              : "hidden"
          )}
        >
          {showSearchRow ? (
            <div className={isMobile ? "w-full" : "min-w-0 flex-1"}>
              <SearchCommandRow
                isMobile={isMobile}
                isDesktop={isDesktop}
                queryOrUrl={queryOrUrl}
                onChangeQuery={setQueryOrUrl}
                intent={intent}
                submitBusy={submitBusy}
                pasting={pasting}
                clipboardSupported={clipboardSupported}
                actionLabel={actionLabel}
                searchHistory={searchHistory}
                onRemoveSearchHistory={onRemoveSearchHistory}
                onClearSearchHistory={onClearSearchHistory}
                onSubmit={() => void handleSubmit()}
                onSelectHistory={(q) => {
                  setQueryOrUrl(q);
                  if (isMobile && mobileSearchOpen) setMobileSearchOpen(false);
                  onSearchCatalog(q);
                }}
                onPaste={() => void handlePaste()}
                onCancelMobileSearch={isMobile && mobileSearchOpen ? handleToggleMobileSearch : undefined}
                onHistoryOpenChange={isMobile ? setMobileHistoryOpen : undefined}
                hideInlineHistoryPopover={isMobile}
                inputRef={inputRef}
              />
            </div>
          ) : null}

          <div
            className={cn(
              isMobile
                ? showMobileLocalRow
                  ? "flex w-full items-center pt-0.5"
                  : "hidden"
                : "flex shrink-0 items-center"
            )}
          >
            <LocalCastDialog
              device={selectedDevice}
              onToast={onToast}
              onSelectDevice={onOpenDeviceDrawer}
              onRequireDevice={onRequireDevice}
              onCastSuccess={onCastSuccess}
            />
          </div>
        </div>

        {isMobile && mobileSearchOpen ? (
          <SearchHistoryPopover
            inline
            open={mobileHistoryOpen && intent !== "url"}
            items={searchHistory}
            filterText={queryOrUrl}
            onSelect={(q) => {
              setQueryOrUrl(q);
              setMobileHistoryOpen(false);
              setMobileSearchOpen(false);
              onSearchCatalog(q);
            }}
            onRemove={(q) => onRemoveSearchHistory?.(q)}
            onClearAll={() => {
              onClearSearchHistory?.();
              setMobileHistoryOpen(false);
            }}
          />
        ) : null}
      </div>
    </header>
  );
}
