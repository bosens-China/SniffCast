import { createElement } from "react";
import { createRoot } from "react-dom/client";
import {
  parseYouTubeUrl,
  type FloatingRemotePayload,
  type RemoteCommandType,
  type ThemeMode,
} from "@sniffcast/shared";
import {
  FloatingRemote,
  createFloatingRemoteStore,
} from "@/components/floating/FloatingRemote";
import "@sniffcast/ui/globals.css";
import { injectMagnetButtons } from "@/lib/content/magnetDom";
import { collectPageContext } from "@/lib/content/pageCollector";
import { fireAndForget, onMessage, sendMessage } from "@/lib/runtime/messaging";
import { themeItem } from "@/lib/runtime/storage";
import { parseThemeMode, resolveIsDark } from "@sniffcast/ui/theme";

function bindShadowRootTheme(
  uiContainer: HTMLElement,
  mountNode: HTMLElement
): () => void {
  let mode: ThemeMode = "system";
  const mq = window.matchMedia("(prefers-color-scheme: dark)");
  let prefersDark = mq.matches;
  let active = true;

  const syncClasses = () => {
    const isDark = resolveIsDark(mode, prefersDark);
    for (const el of [uiContainer, mountNode]) {
      el.classList.toggle("dark", isDark);
      el.classList.toggle("scheme-dark", isDark);
      el.classList.toggle("scheme-light", !isDark);
    }
  };

  syncClasses();

  void themeItem
    .getValue()
    .then((saved) => {
      if (!active) return;
      mode = parseThemeMode(saved);
      syncClasses();
    })
    .catch(() => undefined);

  let unwatchTheme: (() => void) | undefined;
  try {
    unwatchTheme = themeItem.watch((next) => {
      mode = parseThemeMode(next);
      syncClasses();
    });
  } catch {
    // ignore in restricted contexts
  }

  const handleMediaChange = (ev: MediaQueryListEvent) => {
    prefersDark = ev.matches;
    syncClasses();
  };
  mq.addEventListener("change", handleMediaChange);

  return () => {
    active = false;
    try {
      unwatchTheme?.();
    } catch {
      // ignore
    }
    mq.removeEventListener("change", handleMediaChange);
  };
}

export default defineContentScript({
  matches: ["<all_urls>"],
  runAt: "document_idle",
  cssInjectionMode: "ui",
  main(ctx) {
    let lastKnownUrl = window.location.href;
    let mutationTimer: number | null = null;
    const remoteStore = createFloatingRemoteStore(null);

    const sendRemoteCommand = (
      command: RemoteCommandType,
      value?: number | boolean
    ) => {
      fireAndForget(async () => {
        const resp = await sendMessage("REMOTE_COMMAND", { command, value });
        if (resp?.ok && resp.data) {
          remoteStore.setState(resp.data);
        }
      });
    };

    const sendSetFloatingRemoteUi = (ui: {
      visible?: boolean;
      expanded?: boolean;
    }) => {
      remoteStore.patchState(ui);
      fireAndForget(async () => {
        const data = await sendMessage("SET_FLOATING_REMOTE_UI", ui);
        if (data) remoteStore.setState(data);
      });
    };

    const notifyRouteChangeIfNeeded = (force = false) => {
      const currentUrl = window.location.href;
      if (!force && currentUrl === lastKnownUrl) return;
      lastKnownUrl = currentUrl;
      fireAndForget(() =>
        sendMessage("PAGE_URL_CHANGED", { url: currentUrl, title: document.title })
      );
    };

    injectMagnetButtons();
    if (parseYouTubeUrl(window.location.href)) {
      notifyRouteChangeIfNeeded(true);
    }

    const onRouteEvent = () => {
      notifyRouteChangeIfNeeded(true);
    };
    window.addEventListener("yt-navigate-finish", onRouteEvent);
    window.addEventListener("yt-page-data-updated", onRouteEvent);
    window.addEventListener("popstate", onRouteEvent);
    window.addEventListener("hashchange", onRouteEvent);

    const pendingRoots = new Set<Element>();
    const observer = new MutationObserver((mutations) => {
      if (window.location.href !== lastKnownUrl) {
        notifyRouteChangeIfNeeded(false);
      }
      for (const m of mutations) {
        for (const node of m.addedNodes) {
          if (node instanceof Element) {
            pendingRoots.add(node);
          }
        }
      }
      if (pendingRoots.size === 0 || mutationTimer !== null) return;
      mutationTimer = window.setTimeout(() => {
        mutationTimer = null;
        const roots = Array.from(pendingRoots);
        pendingRoots.clear();
        for (const root of roots) {
          if (root.isConnected) {
            injectMagnetButtons(root);
          }
        }
      }, 200);
    });

    if (document.body) {
      observer.observe(document.body, { childList: true, subtree: true });
    }

    const removeCollectListener = onMessage("COLLECT_PAGE_CONTEXT", () =>
      collectPageContext()
    );
    const removeStateListener = onMessage("FLOATING_REMOTE_STATE", ({ data }) => {
      if (data) remoteStore.setState(data);
    });

    fireAndForget(async () => {
      const data = await sendMessage("GET_FLOATING_REMOTE_STATE");
      if (data) remoteStore.setState(data);
    });

    const syncFloatingRemoteState = (payload: FloatingRemotePayload) => {
      remoteStore.setState(payload);
    };

    if (window.self === window.top && document.body) {
      void createShadowRootUi(ctx, {
        name: "sniffcast-remote",
        position: "modal",
        zIndex: 2147483647,
        inheritStyles: false,
        isolateEvents: true,
        onMount: (uiContainer, shadow, shadowHost) => {
          shadowHost.style.setProperty("position", "fixed", "important");
          shadowHost.style.setProperty("inset", "0", "important");
          shadowHost.style.setProperty("width", "100vw", "important");
          shadowHost.style.setProperty("height", "100vh", "important");
          shadowHost.style.setProperty("z-index", "2147483647", "important");
          shadowHost.style.setProperty("pointer-events", "none", "important");
          shadowHost.style.setProperty("display", "block", "important");

          shadow
            .querySelector("html")
            ?.classList.add("pointer-events-none", "bg-transparent");
          uiContainer.className =
            "pointer-events-none m-0 bg-transparent p-0 font-sans text-foreground antialiased";

          const mountNode = document.createElement("div");
          mountNode.className =
            "pointer-events-none fixed inset-0 z-[2147483647] font-sans text-foreground antialiased";
          const cleanupTheme = bindShadowRootTheme(uiContainer, mountNode);
          uiContainer.append(mountNode);

          const root = createRoot(mountNode);
          root.render(
            createElement(FloatingRemote, {
              store: remoteStore,
              onCommand: sendRemoteCommand,
              onSetUi: sendSetFloatingRemoteUi,
              onSyncState: syncFloatingRemoteState,
            })
          );
          return { root, cleanupTheme };
        },
        onRemove: (mounted) => {
          mounted?.cleanupTheme();
          mounted?.root.unmount();
        },
      })
        .then((ui) => {
          if (!ctx.isInvalid) ui.mount();
        })
        .catch((err) => {
          console.warn("[SniffCast] Failed to mount floating remote UI:", err);
        });
    }

    ctx.onInvalidated(() => {
      observer.disconnect();
      pendingRoots.clear();
      if (mutationTimer !== null) {
        window.clearTimeout(mutationTimer);
        mutationTimer = null;
      }
      window.removeEventListener("yt-navigate-finish", onRouteEvent);
      window.removeEventListener("yt-page-data-updated", onRouteEvent);
      window.removeEventListener("popstate", onRouteEvent);
      window.removeEventListener("hashchange", onRouteEvent);
      removeCollectListener();
      removeStateListener();
    });
  },
});
