import { createElement } from "react";
import { createRoot } from "react-dom/client";
import {
  parseYouTubeUrl,
  type FloatingRemotePayload,
  type RemoteCommandType,
} from "@sniffcast/shared";
import {
  FloatingRemote,
  createFloatingRemoteStore,
} from "@/components/floating/FloatingRemote";
import "@/components/floating/floating.css";
import { injectMagnetButtons } from "@/lib/content/magnetDom";
import { collectPageContext } from "@/lib/content/pageCollector";

export default defineContentScript({
  matches: ["<all_urls>"],
  runAt: "document_idle",
  cssInjectionMode: "ui",
  main(ctx) {
    let lastKnownUrl = window.location.href;
    let mutationTimer: number | null = null;
    const remoteStore = createFloatingRemoteStore(null);

    const isValidRemotePayload = (
      val: unknown
    ): val is FloatingRemotePayload => {
      return (
        typeof val === "object" &&
        val !== null &&
        "visible" in val &&
        "expanded" in val &&
        "gatewayOnline" in val
      );
    };

    const sendRemoteCommand = (
      command: RemoteCommandType,
      value?: number | boolean
    ) => {
      try {
        chrome.runtime.sendMessage(
          { type: "REMOTE_COMMAND", command, value },
          (resp) => {
            void chrome.runtime.lastError;
            if (resp?.ok && isValidRemotePayload(resp.data)) {
              remoteStore.setState(resp.data);
            }
          }
        );
      } catch {
        // ignore if extension context invalidated
      }
    };

    const sendSetFloatingRemoteUi = (ui: {
      visible?: boolean;
      expanded?: boolean;
    }) => {
      remoteStore.patchState(ui);
      try {
        chrome.runtime.sendMessage(
          { type: "SET_FLOATING_REMOTE_UI", ...ui },
          (resp) => {
            void chrome.runtime.lastError;
            if (resp?.ok && isValidRemotePayload(resp.data)) {
              remoteStore.setState(resp.data);
            }
          }
        );
      } catch {
        // ignore if extension context invalidated
      }
    };

    const notifyRouteChangeIfNeeded = (force = false) => {
      const currentUrl = window.location.href;
      if (!force && currentUrl === lastKnownUrl) return;
      lastKnownUrl = currentUrl;

      try {
        chrome.runtime.sendMessage(
          {
            type: "PAGE_URL_CHANGED",
            url: currentUrl,
            title: document.title,
          },
          () => {
            void chrome.runtime.lastError;
          }
        );
      } catch {
        // ignore if extension context invalidated
      }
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

    const observer = new MutationObserver(() => {
      if (window.location.href !== lastKnownUrl) {
        notifyRouteChangeIfNeeded(false);
      }
      if (mutationTimer !== null) return;
      mutationTimer = window.setTimeout(() => {
        mutationTimer = null;
        injectMagnetButtons();
      }, 200);
    });

    if (document.body) {
      observer.observe(document.body, { childList: true, subtree: true });
    }

    const onRuntimeMessage = (
      message: { type?: string; data?: unknown },
      _sender: chrome.runtime.MessageSender,
      sendResponse: (response?: unknown) => void
    ) => {
      if (message?.type === "COLLECT_PAGE_CONTEXT") {
        sendResponse({ ok: true, data: collectPageContext() });
        return true;
      }
      if (message?.type === "FLOATING_REMOTE_STATE") {
        if (isValidRemotePayload(message.data)) {
          remoteStore.setState(message.data);
        }
        sendResponse({ ok: true });
        return true;
      }
      return false;
    };

    chrome.runtime.onMessage.addListener(onRuntimeMessage);

    try {
      chrome.runtime.sendMessage(
        { type: "GET_FLOATING_REMOTE_STATE" },
        (resp) => {
          void chrome.runtime.lastError;
          if (resp?.ok && isValidRemotePayload(resp.data)) {
            remoteStore.setState(resp.data);
          }
        }
      );
    } catch {
      // ignore if extension context invalidated
    }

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
        onMount: (uiContainer, _shadow, shadowHost) => {
          shadowHost.style.position = "fixed";
          shadowHost.style.inset = "0";
          shadowHost.style.width = "100vw";
          shadowHost.style.height = "100vh";
          shadowHost.style.zIndex = "2147483647";
          shadowHost.style.pointerEvents = "none";
          shadowHost.style.display = "block";
          uiContainer.style.pointerEvents = "none";

          const mountNode = document.createElement("div");
          mountNode.className = "sc-mount-node";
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
          return root;
        },
        onRemove: (root) => {
          root?.unmount();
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
      if (mutationTimer !== null) {
        window.clearTimeout(mutationTimer);
        mutationTimer = null;
      }
      window.removeEventListener("yt-navigate-finish", onRouteEvent);
      window.removeEventListener("yt-page-data-updated", onRouteEvent);
      window.removeEventListener("popstate", onRouteEvent);
      window.removeEventListener("hashchange", onRouteEvent);
      try {
        chrome.runtime.onMessage.removeListener(onRuntimeMessage);
      } catch {
        // ignore
      }
    });
  },
});
