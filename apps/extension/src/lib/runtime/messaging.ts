import { defineExtensionMessaging } from "@webext-core/messaging";
import type {
  ActiveCastJob,
  CastJobKind,
  FloatingRemotePayload,
  MagnetCandidate,
  PageVideoSummary,
  PlaybackStatus,
  RemoteCommandType,
  TabCastSessionInfo,
  TabSniffSnapshot,
  YouTubePageContext,
} from "@sniffcast/shared";
import type { DiscoveredMediaHint } from "@/lib/sniffer";

export interface CastJobUpdate {
  job: ActiveCastJob | null;
  status?: PlaybackStatus | null;
  completedTitle?: string;
  tabId?: number;
}

export interface StartCastRequest {
  kind: CastJobKind;
  startedAt: number;
  targetKey: string;
  title: string;
  payload: Record<string, unknown>;
  tabId?: number;
  deviceTarget?: string;
  gatewayUrl?: string;
}

export interface StartCastResponse {
  ok: boolean;
  status?: PlaybackStatus;
  job?: ActiveCastJob;
  deduped?: boolean;
  error?: string;
}

export interface PageContextData {
  pageUrl: string;
  pageTitle: string;
  videoSummary: PageVideoSummary;
  magnets: MagnetCandidate[];
  youtube: YouTubePageContext | null;
  discoveredMedia?: DiscoveredMediaHint[];
}

export interface FloatingRemoteUiPatch {
  visible?: boolean;
  expanded?: boolean;
}

export interface OkResult {
  ok: boolean;
  error?: string;
}

export interface RemoteCommandResult extends OkResult {
  data?: FloatingRemotePayload;
}

/** Typed protocol for every runtime / tab message exchanged inside the extension. */
interface ProtocolMap {
  // content script → background (popup/sidepanel also observe PAGE_URL_CHANGED)
  PAGE_URL_CHANGED(data: { url: string; title?: string }): void;
  GET_FLOATING_REMOTE_STATE(): FloatingRemotePayload;
  SET_FLOATING_REMOTE_UI(data: FloatingRemoteUiPatch): FloatingRemotePayload;
  REMOTE_COMMAND(data: { command: RemoteCommandType; value?: number | boolean }): RemoteCommandResult;
  SWITCH_YOUTUBE_QUALITY(data: { height: number; sessionId: string }): OkResult;
  CAST_MAGNET_FROM_PAGE(data: { magnetUri: string; title: string }): OkResult;
  // popup / sidepanel → background
  START_CAST(data: StartCastRequest): StartCastResponse;
  GET_ACTIVE_CAST_JOB(): ActiveCastJob | null;
  CLEAR_CAST_JOB(): void;
  GET_TAB_CAST_SESSIONS(): TabCastSessionInfo[];
  CAST_STARTED(data: {
    status: PlaybackStatus;
    tabId?: number;
    deviceTarget?: string;
    expand?: boolean;
  }): FloatingRemotePayload;
  SHOW_FLOATING_REMOTE(data: { tabId?: number; expand?: boolean }): FloatingRemotePayload;
  GET_YOUTUBE_COOKIES(): string | null;
  GET_ACTIVE_TAB_SNAPSHOT(): TabSniffSnapshot | null;
  CLEAR_TAB_SNIFF(data: { tabId: number }): void;
  // background → popup / sidepanel broadcasts (receivers may be closed)
  CAST_JOB_UPDATED(data: CastJobUpdate): void;
  CAST_SESSIONS_UPDATED(data: TabCastSessionInfo[]): void;
  // background → content script (per tab)
  COLLECT_PAGE_CONTEXT(): PageContextData;
  FLOATING_REMOTE_STATE(data: FloatingRemotePayload): void;
}

export const { sendMessage, onMessage } = defineExtensionMessaging<ProtocolMap>();

/**
 * Fire-and-forget send: swallows "receiving end does not exist" (closed popup/sidepanel)
 * and invalidated-extension-context errors.
 */
export function fireAndForget(send: () => Promise<unknown>): void {
  try {
    void send().catch(() => undefined);
  } catch {
    // extension context invalidated
  }
}

/** Resolve with the response, or `undefined` on error / after `timeoutMs`. */
export async function sendWithTimeout<T>(
  send: () => Promise<T>,
  timeoutMs = 1000
): Promise<T | undefined> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    return await Promise.race([
      send().catch(() => undefined),
      new Promise<undefined>((resolve) => {
        timer = setTimeout(() => resolve(undefined), timeoutMs);
      }),
    ]);
  } catch {
    return undefined;
  } finally {
    if (timer !== undefined) clearTimeout(timer);
  }
}
