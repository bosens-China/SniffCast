export interface LocalEntry {
  id: string;
  name: string;
  kind: "audio" | "video" | "folder";
  size?: number;
  modified?: number;
  parent?: string;
  path?: string;
}

export interface LocalQuery {
  folder: string;
  query: string;
  all_files: boolean;
  sort: "name" | "recent" | "size";
  offset: number;
}

export interface LocalPage {
  admin: boolean;
  suggestions: { name: string; path: string }[];
  items: LocalEntry[];
  total: number;
  skipped: number;
}

export type LocalSource = { library_id: string } | { upload_id: string };
export type LocalCast = LocalSource & { device_target?: string; start_position?: number; fit_portrait?: boolean };
export type UploadGoal = "remaining" | "all";
export type SelectUploadGoal = (goal: UploadGoal) => Promise<void>;

export const DIRECT_UPLOAD_LIMIT = 64 * 1024 ** 2;

type Progress = (loaded: number, speed: number) => void;
type Receipt = { upload_id: string };
type UploadSession = Receipt & { writer: string; block: number; next: number };
type PartResult = { playable: boolean; next: number | null; tail_ready?: boolean; stopped?: boolean };

function send<T>(
  url: string,
  content: Blob | string,
  signal: AbortSignal,
  headers: Record<string, string>,
  progress?: (loaded: number) => void,
): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", url);
    for (const [name, value] of Object.entries(headers)) xhr.setRequestHeader(name, value);
    xhr.responseType = "json";
    const abort = () => xhr.abort();
    xhr.upload.onprogress = ({ loaded }) => progress?.(loaded);
    xhr.onload = () => {
      if (xhr.status === 200 && xhr.response) resolve(xhr.response);
      else reject(new Error(typeof xhr.response?.detail === "string" ? xhr.response.detail : "上传失败，请重试"));
    };
    xhr.onerror = () => reject(new Error("上传中断，请检查网关连接"));
    xhr.onabort = () => reject(new Error("已取消上传"));
    xhr.onloadend = () => signal.removeEventListener("abort", abort);
    if (signal.aborted) return reject(new Error("已取消上传"));
    signal.addEventListener("abort", abort, { once: true });
    xhr.send(content);
  });
}

/** Keep feeding the TV while the gateway waits for the DLNA play command to finish. */
export async function uploadAndCastLocal(
  baseUrl: string,
  file: File,
  controller: AbortController,
  onProgress: Progress,
  cast: (source: Receipt) => Promise<void>,
  onSession: (choose: SelectUploadGoal) => void,
  onTailReady: (ready: boolean) => void,
) {
  const api = baseUrl + "/api/local/";
  const { signal } = controller;
  const start = performance.now();
  let sent = 0;
  const report = (loaded: number) => {
    const total = sent + loaded;
    onProgress(total, total * 1000 / Math.max(1, performance.now() - start));
  };
  const binary = { "Content-Type": "application/octet-stream" };
  if (file.size <= DIRECT_UPLOAD_LIMIT) {
    const source = await send<Receipt>(api + "upload", file, signal,
      { ...binary, "X-Media-Name": encodeURIComponent(file.name) }, report);
    if (!signal.aborted) await cast(source);
    return "complete";
  }

  const session = await send<UploadSession>(api + "start", JSON.stringify({ title: file.name, size: file.size }),
    signal, { "Content-Type": "application/json" });
  const id = session.upload_id;
  const key = { "X-Upload-Key": session.writer };
  let verified = false;
  onSession(async (goal) => {
    await send(api + "goal/" + id + "/" + goal, "", signal, key);
    if (goal === "all") verified = false;
  });
  let next: number | null = session.next;
  let casting: Promise<void> | undefined;
  let castError: Error | undefined;
  const cancel = () => {
    void fetch(api + "cancel/" + id, { method: "POST", headers: key, keepalive: true }).catch(() => {});
  };
  try {
    while (next !== null) {
      if (next === -1) {
        onProgress(sent, 0);
        const status: PartResult = await send(api + "next/" + id, "", signal, key);
        if (status.stopped) {
          cancel();
          return "stopped";
        }
        if (Boolean(status.tail_ready) !== verified) {
          verified = Boolean(status.tail_ready);
          onTailReady(verified);
        }
        next = status.next;
        continue;
      }
      const offset: number = next * session.block;
      const blob = file.slice(offset, offset + session.block);
      const result: PartResult = await send<PartResult>(api + "part/" + id + "/" + next, blob,
        signal, { ...binary, ...key }, report);
      sent += blob.size;
      next = result.next;
      if (result.playable && !casting && !signal.aborted) {
        casting = cast({ upload_id: id }).catch((err) => {
          castError = err instanceof Error ? err : new Error("投屏失败");
          controller.abort();
        });
      }
    }
    await casting;
    if (castError) throw castError;
    return "complete";
  } catch (err) {
    if (verified && !castError) return "remaining";
    if (next !== null) cancel();
    throw castError ?? err;
  }
}
