import { useCallback, useEffect, useRef, useState } from "react";
import { isIosMobileDevice, isStandaloneDisplayMode } from "./helpers";

interface BeforeInstallPromptEvent extends Event {
  readonly platforms: string[];
  readonly userChoice: Promise<{
    outcome: "accepted" | "dismissed";
    platform: string;
  }>;
  prompt(): Promise<void>;
}

export interface PwaLifecycleState {
  isSecureContext: boolean;
  isStandalone: boolean;
  isIos: boolean;
  canInstall: boolean;
  updateAvailable: boolean;
  installApp: () => Promise<"accepted" | "dismissed" | "unavailable">;
  applyUpdate: () => void;
  dismissUpdate: () => void;
}

export function usePwaLifecycle(): PwaLifecycleState {
  const isSecureContext =
    typeof window !== "undefined" && Boolean(window.isSecureContext);
  const [isStandalone, setIsStandalone] = useState(isStandaloneDisplayMode);
  const [isIos] = useState(isIosMobileDevice);
  const [canInstall, setCanInstall] = useState(false);
  const [updateAvailable, setUpdateAvailable] = useState(false);

  const installPromptRef = useRef<BeforeInstallPromptEvent | null>(null);
  const waitingWorkerRef = useRef<ServiceWorker | null>(null);
  const applyingUpdateRef = useRef(false);

  useEffect(() => {
    if (typeof window === "undefined") return;

    const handleBeforeInstallPrompt = (event: Event) => {
      event.preventDefault();
      installPromptRef.current = event as BeforeInstallPromptEvent;
      setCanInstall(true);
    };

    const handleAppInstalled = () => {
      installPromptRef.current = null;
      setCanInstall(false);
      setIsStandalone(isStandaloneDisplayMode());
    };

    const mq =
      typeof window.matchMedia === "function"
        ? window.matchMedia("(display-mode: standalone)")
        : null;
    const handleDisplayModeChange = () => {
      setIsStandalone(isStandaloneDisplayMode());
    };

    window.addEventListener("beforeinstallprompt", handleBeforeInstallPrompt);
    window.addEventListener("appinstalled", handleAppInstalled);
    mq?.addEventListener("change", handleDisplayModeChange);

    return () => {
      window.removeEventListener(
        "beforeinstallprompt",
        handleBeforeInstallPrompt
      );
      window.removeEventListener("appinstalled", handleAppInstalled);
      mq?.removeEventListener("change", handleDisplayModeChange);
    };
  }, []);

  useEffect(() => {
    if (
      !import.meta.env.PROD ||
      !isSecureContext ||
      typeof navigator === "undefined" ||
      !("serviceWorker" in navigator)
    ) {
      return;
    }

    let disposed = false;
    let registrationRef: ServiceWorkerRegistration | null = null;

    const markWaiting = (worker: ServiceWorker | null) => {
      if (disposed || !worker || !navigator.serviceWorker.controller) return;
      waitingWorkerRef.current = worker;
      setUpdateAvailable(true);
    };

    const handleUpdateFound = () => {
      const installing = registrationRef?.installing;
      if (!installing) return;
      installing.addEventListener("statechange", () => {
        if (installing.state === "installed") {
          markWaiting(installing);
        }
      });
    };

    const handleControllerChange = () => {
      if (applyingUpdateRef.current) {
        window.location.reload();
      }
    };

    navigator.serviceWorker.addEventListener(
      "controllerchange",
      handleControllerChange
    );

    void navigator.serviceWorker
      .register("/sw.js", { scope: "/" })
      .then((registration) => {
        if (disposed) return;
        registrationRef = registration;
        if (registration.waiting) {
          markWaiting(registration.waiting);
        }
        registration.addEventListener("updatefound", handleUpdateFound);
      })
      .catch(() => {
        // Ignore SW registration failure on unsupported / non-HTTPS hosts
      });

    return () => {
      disposed = true;
      registrationRef?.removeEventListener("updatefound", handleUpdateFound);
      navigator.serviceWorker.removeEventListener(
        "controllerchange",
        handleControllerChange
      );
    };
  }, [isSecureContext]);

  const installApp = useCallback(async () => {
    const promptEvent = installPromptRef.current;
    if (!promptEvent) return "unavailable" as const;

    installPromptRef.current = null;
    setCanInstall(false);
    try {
      await promptEvent.prompt();
      const choice = await promptEvent.userChoice;
      return choice.outcome;
    } catch {
      return "unavailable" as const;
    }
  }, []);

  const applyUpdate = useCallback(() => {
    const waiting = waitingWorkerRef.current;
    if (!waiting) return;
    applyingUpdateRef.current = true;
    setUpdateAvailable(false);
    waiting.postMessage({ type: "SKIP_WAITING" });
  }, []);

  const dismissUpdate = useCallback(() => {
    setUpdateAvailable(false);
  }, []);

  return {
    isSecureContext,
    isStandalone,
    isIos,
    canInstall,
    updateAvailable,
    installApp,
    applyUpdate,
    dismissUpdate,
  };
}
