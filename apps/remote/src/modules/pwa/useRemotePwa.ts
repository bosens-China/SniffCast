import { useCallback, useEffect, useRef, useState } from "react";
import type { RemoteSection } from "@/modules/layout/types";
import { clearLaunchIntentFromUrl, parseLaunchIntent } from "./helpers";
import { usePwaLifecycle } from "./usePwaLifecycle";
import { useScreenWakeLock } from "./useScreenWakeLock";

interface UseRemotePwaOptions {
  onSelectSection: (section: RemoteSection) => void;
  onStartSniff: (url: string) => Promise<unknown>;
  onSearchCatalog: (query: string) => void | Promise<void>;
  onCloseMiniOverlay: () => void;
}

export function useRemotePwa({
  onSelectSection,
  onStartSniff,
  onSearchCatalog,
  onCloseMiniOverlay,
}: UseRemotePwaOptions) {
  const pwa = usePwaLifecycle();
  const wakeLock = useScreenWakeLock();
  const [focusModeOpen, setFocusModeOpen] = useState(false);

  const intentConsumedRef = useRef(false);
  const actionsRef = useRef({
    onSelectSection,
    onStartSniff,
    onSearchCatalog,
  });

  useEffect(() => {
    actionsRef.current = {
      onSelectSection,
      onStartSniff,
      onSearchCatalog,
    };
  }, [onSelectSection, onStartSniff, onSearchCatalog]);

  useEffect(() => {
    if (intentConsumedRef.current) return;
    intentConsumedRef.current = true;

    const pathname = window.location.pathname.replace(/\/+$/, "") || "/";
    if (pathname !== "/" && pathname !== "/index.html") {
      return;
    }

    const intent = parseLaunchIntent(window.location.search);
    if (!intent.section && !intent.sniffUrl && !intent.searchQuery) {
      return;
    }

    clearLaunchIntentFromUrl();

    if (intent.sniffUrl) {
      void actionsRef.current.onStartSniff(intent.sniffUrl);
      return;
    }
    if (intent.searchQuery) {
      actionsRef.current.onSelectSection("discover");
      void actionsRef.current.onSearchCatalog(intent.searchQuery);
      return;
    }
    if (intent.section) {
      actionsRef.current.onSelectSection(intent.section);
    }
  }, []);

  const enterFocusMode = useCallback(() => {
    onCloseMiniOverlay();
    setFocusModeOpen(true);
  }, [onCloseMiniOverlay]);

  const exitFocusMode = useCallback(() => {
    setFocusModeOpen(false);
  }, []);

  return {
    pwa,
    wakeLock,
    focusModeOpen,
    enterFocusMode,
    exitFocusMode,
  };
}
