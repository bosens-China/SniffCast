import { useState } from "react";
import type { DlnaDevice, PlaybackStatus } from "@sniffcast/shared";
import { remoteApi } from "@/modules/hooks/client";
import { triggerHaptic } from "@/modules/pwa/helpers";
import { resolvePlaybackBadgeInfo } from "@/modules/sniff/helpers";

interface UsePlaybackControlsOptions {
  status: PlaybackStatus | null;
  selectedDevice: DlnaDevice | null;
  wsConnected: boolean;
  onStatusUpdated: (status: PlaybackStatus) => void;
  onToast: (message: string, isError?: boolean) => void;
}

export function usePlaybackControls({
  status,
  selectedDevice,
  wsConnected,
  onStatusUpdated,
  onToast,
}: UsePlaybackControlsOptions) {
  const [seekDraft, setSeekDraft] = useState<number | null>(null);
  const [volDraft, setVolDraft] = useState<number | null>(null);
  const [busyAction, setBusyAction] = useState<string | null>(null);

  const transportState = status?.transport_state;
  const isPlaying = transportState === "PLAYING";
  const badge = resolvePlaybackBadgeInfo(transportState, wsConnected);
  const tvName = status?.device?.name || selectedDevice?.name || "未连接投屏设备";
  const duration = Math.max(0, Math.floor(Number(status?.duration) || 0));
  const position = Math.max(0, Math.floor(Number(status?.position) || 0));
  const sliderMax = duration > 0 ? duration : 100;
  const clampedPos = duration > 0 ? Math.min(position, duration) : 0;
  const displayPos = seekDraft !== null ? seekDraft : clampedPos;

  const volume = Math.min(100, Math.max(0, Math.round(Number(status?.volume) || 0)));
  const displayVol = volDraft !== null ? volDraft : volume;
  const muted = Boolean(status?.muted);
  const mediaTitle = status?.media?.title?.trim() || "等待投屏播放...";
  const controlsDisabled = !selectedDevice && !status?.device;

  const runAction = async (
    key: string,
    fn: () => Promise<PlaybackStatus>,
    hapticMs = 10
  ) => {
    triggerHaptic(hapticMs);
    setBusyAction(key);
    try {
      const next = await fn();
      onStatusUpdated(next);
    } catch (err) {
      onToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      setBusyAction(null);
    }
  };

  const togglePlay = () =>
    runAction("toggle", () => (isPlaying ? remoteApi.pause() : remoteApi.play()), 12);
  const stop = () => runAction("stop", () => remoteApi.stop(), 16);
  const seekTo = (target: number) => {
    setSeekDraft(null);
    return runAction("seek", () => remoteApi.seek(target), 10);
  };
  const seekRelative = (delta: number) =>
    runAction(`rel_${delta}`, () => remoteApi.seekRelative(delta), 10);
  const toggleMute = () => runAction("mute", () => remoteApi.setMute(!muted), 10);
  const commitVolume = (target: number) => {
    const clamped = Math.max(0, Math.min(100, Math.round(target)));
    setVolDraft(null);
    return runAction("volume", () => remoteApi.setVolume(clamped), 8);
  };
  const stepVolume = (delta: number) => commitVolume((muted ? 0 : displayVol) + delta);

  return {
    transportState,
    isPlaying,
    badge,
    tvName,
    duration,
    position,
    sliderMax,
    displayPos,
    displayVol,
    muted,
    mediaTitle,
    controlsDisabled,
    seekDraft,
    setSeekDraft,
    volDraft,
    setVolDraft,
    busyAction,
    togglePlay,
    stop,
    seekTo,
    seekRelative,
    toggleMute,
    commitVolume,
    stepVolume,
  };
}
